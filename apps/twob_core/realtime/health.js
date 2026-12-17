// Health of the websocket service, for Docker or a monitor: exit 0 only if the service of 2B runs and
// its rule for live messages is loaded.     node apps/twob_core/realtime/health.js

const { get_redis_subscriber } = require("../../frappe/node_utils");
const { KEY } = require("./status");

const end = (code, text) => {
	console.log(text);
	process.exit(code);
};
setTimeout(() => end(1, "no answer from Redis"), 4000);
(async () => {
	const client = get_redis_subscriber();
	client.on("error", () => {});
	await client.connect();
	const status = JSON.parse((await client.get(KEY)) || "{}");
	if (!status.started) end(1, "no signal from the websocket service of 2B");
	if (!status.guarded) end(1, "started without server.js");
	if (!status.rule) end(1, "the 2B rule is not loaded: no live messages are sent");
	end(0, "the 2B rule is in force");
})().catch(() => end(1, "status not readable"));
