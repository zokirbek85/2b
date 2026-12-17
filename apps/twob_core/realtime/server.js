// The websocket service of 2B (G54): Frappe's service, without its way of sending to everybody.
//
//     node apps/twob_core/realtime/server.js        instead of  node apps/frappe/socketio.js
//
// Frappe's service sends every message of a room to all its members, and loads the rule of an app for
// each connection, after its own. If the rule does not load, Frappe goes on without it. Here
//   1. Frappe's own sending is never connected: it receives no message at all;
//   2. the 2B rule is loaded first, and applied to a connection together with Frappe's part;
//   3. a connection without the rule stays open but is in no room, and nobody listens to its wishes.
// So a fault means "no live messages", never "messages without a check". Everything else (the desk,
// saving, reports) does not use this service. Frappe's files are not changed.

const Module = require("node:module");
const path = require("node:path");
const node_utils = require("../../frappe/node_utils");
const { status, failed, start } = require("./status");

const FRAPPE_HANDLERS = require.resolve("../../frappe/realtime/handlers.js");
const CHANNELS = ["events", "twob:events"];

// ------------------------------------------------------------ 1. Frappe's own sending
const real_client = node_utils.get_redis_subscriber;
node_utils.get_redis_subscriber = (...args) => {
	const client = real_client(...args);
	const subscribe = client.subscribe.bind(client);
	client.subscribe = (channel, listener, ...rest) =>
		CHANNELS.includes(channel) ? Promise.resolve() : subscribe(channel, listener, ...rest);
	return client;
};

// ------------------------------------------------------------ 2. the rule
let rule = null;
try {
	rule = require("./handlers");
	if (typeof rule !== "function" || typeof rule.listen !== "function") throw new TypeError();
	rule.listen(real_client);
} catch {
	rule = null;
	failed(null, "the 2B rule could not be loaded");
}
// Frappe would load the file again for every connection and log the full text of an error in it.
const RULE_FILE = path.join(__dirname, "handlers.js");
require.cache[RULE_FILE] = Object.assign(new Module(RULE_FILE), { filename: RULE_FILE, loaded: true, exports: () => {} });

// ------------------------------------------------------------ 3. every connection
function lock(socket) {
	for (const event of socket.eventNames()) {
		if (!["ping", "disconnect"].includes(event)) socket.removeAllListeners(event);
	}
	for (const room of [...socket.rooms]) if (room !== socket.id) socket.leave(room);
}

const frappe_handlers = require(FRAPPE_HANDLERS);
require.cache[FRAPPE_HANDLERS].exports = function guarded_handlers(socket) {
	try {
		frappe_handlers(socket);
		if (!rule) return lock(socket);
		rule(socket);
	} catch {
		lock(socket);
		failed(socket.nsp.name.slice(1), "a connection could not be secured");
	}
};

status.guarded = true;
status.rule = Boolean(rule);
start();
require(path.join(path.dirname(FRAPPE_HANDLERS), "index.js"));
