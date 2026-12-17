// Live messages go only to active people who may open the document they are about (G54), and name
// only people whom the receiver may see (G46).
//
// Frappe puts a connection into rooms and sends every message of a room to all of them. It checks a
// right only at the entrance of some rooms. Here every message is checked for every receiver at the
// moment of sending, by the server, with the sign-in of the receiver (twob_core/live.py):
//   doc:TYPE/NAME     the receiver may open the document
//   doctype:TYPE      the same for the document the message names, e.g. "PINV-0001 was changed"
//   user:ADDRESS      the person is active, and may open the document if the message names one
//   all               Frappe sends here whatever has no receiver; only the messages in SITE_MESSAGES
//   task_progress:ID  the person who asked for the task
// Everything else is not sent. Without an answer from the server nothing is sent. Live messages only
// refresh a screen: a message that is not sent shows up with the next loading of the page.
//
// Loaded by server.js, the websocket service of 2B. Frappe's own service would load this file as well,
// for every connection, after its own handlers; therefore the connection also leaves the rooms Frappe
// has put it into and enters rooms with another name. live.py sends on a channel of its own, which
// Frappe's service does not hear. A fault is logged with a fixed text and never with the message.

const { get_redis_subscriber } = require("../../frappe/node_utils");
const { failed, start } = require("./status");

const CHANNELS = ["twob:events", "events"]; // live.py; a process that has not loaded 2B yet
const CHECK = "/api/method/twob_core.live.check";
const TIMEOUT = 10000; // ms for one answer
const QUESTION = 2000; // characters of one question; the address of a request is limited to 4094
const MOST_WAITING = 1000; // messages per connection
const MOST_TASKS = 10000;
const ADDRESS = /[\w.+'-]+@[\w-]+(?:\.[\w-]+)+/g;
const TECHNICAL = ["Administrator", "Guest"];

const list_room = (doctype) => `doctype:${doctype}`;
const doc_room = (doctype, docname) => `doc:${doctype}/${docname}`;
const viewers_room = (doctype, docname) => `open_doc:${doctype}/${docname}`;
const user_room = (user) => `user:${user}`;
const task_room = (task) => `task_progress:${task}`;
const SITE_ROOM = "all";
const WEBSITE_ROOM = "website";
const ours = (room) => `twob:${room}`;

// ------------------------------------------------------------ which documents is a message about?

// results of a bulk job of Frappe HR: {success: [{doc: link, employee}], failure: [employee]}
const bulk_result = (doctype) => (message) => [
	...(message.success || []).flatMap((row) => [
		[doctype, /<a [^>]*>([^<]*)<\/a>/.exec(row.doc)?.[1]],
		["Employee", row.employee],
	]),
	...(message.failure || []).map((employee) => ["Employee", employee]),
];

// messages to the whole site that are passed on, with the documents they are about
const SITE_MESSAGES = {
	"version-update": () => [], // "reload the page" after an update; names no document
	data_import_refresh: (message) => [["Bank Statement Import", message.data_import]],
	ledger_merge_progress: (message) => [["Ledger Merge", message.ledger_merge]],
	ledger_merge_refresh: (message) => [["Ledger Merge", message.ledger_merge]],
	kanban_board_update: (message) => [["Kanban Board", message.board_name]],
	completed_bulk_salary_structure_assignment: bulk_result("Salary Structure Assignment"),
	completed_bulk_leave_allocation: bulk_result("Leave Allocation"),
	completed_bulk_leave_policy_assignment: bulk_result("Leave Policy Assignment"),
	completed_bulk_shift_assignment: bulk_result("Shift Assignment"),
	completed_bulk_shift_schedule_assignment: bulk_result("Shift Schedule Assignment"),
	completed_bulk_shift_request_processing: bulk_result("Shift Request"),
};
const POS = "poe_"; // poe_<POS Opening Entry>, with the whole closing entry inside

const named_in = (message) =>
	[message, message.doc].filter((doc) => doc?.doctype && doc?.name).map((doc) => [doc.doctype, doc.name]);

// [type, name] pairs the receiver must be able to open; null = the message is not sent
function documents_of(room, event, message) {
	if (room.startsWith("doc:")) {
		const cut = room.indexOf("/");
		const doctype = room.slice("doc:".length, cut);
		// after renaming, the document is found under its new name
		return [[doctype, event === "doc_rename" ? message.new : room.slice(cut + 1)]];
	}
	if (room.startsWith("doctype:")) {
		return message.name ? [[room.slice("doctype:".length), message.name]] : null;
	}
	if (room.startsWith("user:")) return named_in(message);
	if (room.startsWith("task_progress:")) return [];
	if (room !== SITE_ROOM) return null;
	if (event.startsWith(POS)) return [["POS Opening Entry", event.slice(POS.length)], ...named_in(message)];
	if (!Object.hasOwn(SITE_MESSAGES, event)) return null;
	const documents = [...SITE_MESSAGES[event](message), ...named_in(message)];
	return documents.length || event === "version-update" ? documents : null;
}

function people_in(message) {
	const doc = message.doc || {};
	const authors = [doc.owner, doc.modified_by].filter(Boolean);
	// a mail has addresses of customers as well; they are no accounts
	const named = message.key?.includes("communication") ? [] : JSON.stringify(message).match(ADDRESS) || [];
	return [...new Set([...authors, ...named])].filter((name) => !TECHNICAL.includes(name));
}

// ------------------------------------------------------------ the question before sending

const fault = (socket, reason) => {
	failed(socket.nsp.name.slice(1), reason);
	return null;
};

// the answer of the server for this person, or null
async function ask(socket, documents, users) {
	let answer;
	try {
		const args = { documents: JSON.stringify(documents), users: JSON.stringify(users) };
		const res = await socket.frappe_request(CHECK, args, { signal: AbortSignal.timeout(TIMEOUT) });
		// this person may not use the site: no fault, but no message either
		if ([401, 403].includes(res.status)) return null;
		if (!res.ok) return fault(socket, "the server could not check the rights");
		answer = (await res.json()).message;
	} catch (err) {
		return fault(socket, err.name === "TimeoutError" ? "the server did not answer in time" : "no usable answer from the server");
	}
	if (!answer || !("user" in answer)) return fault(socket, "no usable answer from the server");
	if (answer.faults) fault(socket, "the right to a document could not be checked");
	if (answer.user === socket.user) return answer;
	// signed out, disabled or signed in as somebody else: this connection has ended
	socket.disconnect(true);
	return null;
}

const key = (document) => JSON.stringify(document.map(String));

// Sends the waiting messages of one connection in their order. All that wait at this moment share a
// question, so many changes at once do not become many requests. The question is always asked after
// the messages have arrived: no answer is kept for later messages.
async function send_waiting(socket) {
	while (socket.twob_waiting.length && socket.connected) {
		const items = socket.twob_waiting.splice(0);
		const allowed = new Map();
		const visible = new Set([socket.user]);
		const open = (item) => item.documents.every((document) => allowed.get(key(document)) !== false);
		let users = [...new Set(items.flatMap((item) => item.users))].filter((user) => user !== socket.user);
		let first = true;
		let known = true;
		while (known) {
			// the next documents of messages that are not refused yet
			const part = [];
			const asked = new Set();
			let size = 0;
			for (const item of items.filter(open)) {
				for (const document of item.documents) {
					const id = key(document);
					if (allowed.has(id) || asked.has(id)) continue;
					size += encodeURIComponent(id).length + 3;
					if (part.length && size > QUESTION) break;
					asked.add(id);
					part.push(document.map(String));
				}
				if (size > QUESTION) break;
			}
			const names = [];
			for (size = part.length ? size : 0; users.length; ) {
				size += encodeURIComponent(users[0]).length + 9;
				if ((names.length || part.length) && size > QUESTION) break;
				names.push(users.shift());
			}
			if (!first && !part.length && !names.length) break;
			first = false;
			const answer = await ask(socket, part, names);
			if (!answer) known = false;
			else {
				part.forEach((document, i) => allowed.set(key(document), answer.documents[i] === true));
				answer.users.forEach((user) => visible.add(user));
			}
		}
		if (!known) continue; // not known: not sent
		for (const item of items) {
			if (!item.documents.every((document) => allowed.get(key(document)) === true)) continue;
			const message = item.message_for(visible);
			if (message !== null) socket.emit(item.event, message);
		}
	}
}

function send(socket, item) {
	if (socket.twob_waiting.length >= MOST_WAITING) socket.twob_waiting.shift();
	socket.twob_waiting.push(item);
	if (socket.twob_sending) return;
	socket.twob_sending = true;
	send_waiting(socket)
		.catch(() => fault(socket, "error while sending"))
		.finally(() => (socket.twob_sending = false));
}

// The web server closes a connection that was kept open, just when a question is sent over it. Without
// a second try a right is not confirmed: an open list stays without messages, or a message is lost.
function ask_twice(socket) {
	const request = socket.frappe_request;
	socket.frappe_request = (...args) =>
		request(...args).catch((err) => {
			if (err.name === "TimeoutError") throw err;
			return request(...args);
		});
}

// ------------------------------------------------------------ rooms

function members(nsp, room) {
	const ids = nsp.adapter.rooms.get(ours(room)) || [];
	return [...ids].map((id) => nsp.sockets.get(id)).filter(Boolean);
}

function tell_viewers(nsp, doctype, docname) {
	const room = viewers_room(doctype, docname);
	const viewers = members(nsp, room);
	const users = [...new Set(viewers.map((viewer) => viewer.user))];
	for (const viewer of viewers) {
		const message_for = (visible) => {
			const shown = users.filter((user) => visible.has(user));
			const others = shown.some((user) => user !== viewer.user);
			// a lone viewer hears nothing, unless the others have just left
			if (!others && !viewer.twob_told.has(room)) return null;
			others ? viewer.twob_told.add(room) : viewer.twob_told.delete(room);
			return { doctype, docname, users: shown };
		};
		send(viewer, { event: "doc_viewers", documents: [[doctype, docname]], users, message_for });
	}
}

function relay(io, { event, message, room, namespace }) {
	if (!room || !namespace || !event) return;
	message = message || {};
	let receivers = members(io.of(`/${namespace}`), room);
	if (!receivers.length) return;
	let documents = documents_of(room, event, message);
	const is_list = room.startsWith("doctype:");
	if (!documents && is_list && message.user) {
		// "a file was imported" names no document, so nobody can be checked: only for the author
		receivers = receivers.filter((socket) => socket.user === message.user);
		documents = [];
	}
	if (!documents) return;
	const people = room.startsWith("doc:") ? people_in(message) : [];
	for (const socket of receivers) {
		const message_for = (visible) => {
			if (!people.every((user) => visible.has(user))) return null;
			if (!is_list || message.user === socket.user) return message;
			const { user, ...rest } = message; // the list does not use the address
			return rest;
		};
		send(socket, { event, documents, users: people, message_for });
	}
}

let subscriber = null;
let server = null;
let new_client = get_redis_subscriber;
function listen(make_client) {
	if (subscriber) return;
	new_client = make_client || new_client; // server.js: the one that Frappe's part does not get
	subscriber = new_client();
	subscriber.on("error", (err) => console.warn("twob_core: redis error", err.code));
	const hear = (text) => {
		if (!server) return; // nobody is connected
		let site = null;
		try {
			const sent = JSON.parse(text);
			site = sent.namespace;
			relay(server, sent);
		} catch {
			failed(site, "a message could not be read");
		}
	};
	subscriber
		.connect()
		.then(() => Promise.all(CHANNELS.map((channel) => subscriber.subscribe(channel, hear))))
		.catch(() => {
			failed(null, "live messages are not received");
			subscriber = null; // the next connection tries again
		});
}

// A task has no owner on the server. Its number belongs to the first person who asks for it: the
// browser does this when it starts the task.
const tasks = new Map();
function owns_task(socket, task) {
	const id = `${socket.nsp.name} ${task}`;
	if (!tasks.has(id)) {
		if (tasks.size >= MOST_TASKS) tasks.delete(tasks.keys().next().value);
		tasks.set(id, socket.user);
	}
	return tasks.get(id) === socket.user;
}

module.exports = function twob_handlers(socket) {
	// first of all: Frappe's own sending must not reach this connection
	for (const room of [user_room(socket.user), WEBSITE_ROOM, SITE_ROOM]) socket.leave(room);
	// instead of Frappe's handler for the same event; a guest receives no live messages
	const on = (event, handler) => {
		socket.removeAllListeners(event);
		if (socket.user !== "Guest") socket.on(event, handler);
	};
	const open = new Map();
	ask_twice(socket);
	socket.twob_told = new Set();
	socket.twob_waiting = [];
	socket.twob_sending = false;

	on("doctype_subscribe", (doctype) => {
		socket.has_permission(doctype).then(() => socket.join(ours(list_room(doctype))));
	});
	on("doctype_unsubscribe", (doctype) => socket.leave(ours(list_room(doctype))));

	on("doc_subscribe", (doctype, docname) => {
		socket.has_permission(doctype, docname).then(() => socket.join(ours(doc_room(doctype, docname))));
	});
	on("doc_unsubscribe", (doctype, docname) => socket.leave(ours(doc_room(doctype, docname))));

	for (const event of ["task_subscribe", "progress_subscribe"]) {
		on(event, (task) => {
			if (typeof task === "string" && owns_task(socket, task)) socket.join(ours(task_room(task)));
		});
	}
	on("task_unsubscribe", (task) => socket.leave(ours(task_room(task))));

	on("doc_open", (doctype, docname) => {
		if (!doctype || !docname) return;
		socket.has_permission(doctype, docname).then(() => {
			const room = viewers_room(doctype, docname);
			socket.join(ours(room));
			open.set(room, [doctype, docname]);
			tell_viewers(socket.nsp, doctype, docname);
		});
	});
	on("doc_close", (doctype, docname) => {
		const room = viewers_room(doctype, docname);
		socket.leave(ours(room));
		open.delete(room);
		tell_viewers(socket.nsp, doctype, docname);
	});

	socket.on("disconnect", () => {
		for (const [doctype, docname] of open.values()) tell_viewers(socket.nsp, doctype, docname);
	});

	if (socket.user === "Guest") return;
	socket.join(ours(user_room(socket.user)));
	if (socket.user_type === "System User") socket.join(ours(SITE_ROOM));
	server = socket.nsp.server;
	listen();
	start();
};
module.exports.listen = listen;
