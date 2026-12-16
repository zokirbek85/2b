// G46: live messages name only people whom the receiver may see.
//
// Frappe sends three kinds of live messages with the address of a person to everybody in a room:
//   doc_viewers     who has this document open         -> only the viewers the receiver may see
//   docinfo_update  a new comment, like, assignment   -> not sent if it names a hidden person; the next
//                                                        load shows the entry with a neutral author
//   list_update     "somebody changed this document"  -> without the address; the list does not use it
// Shared master data (customers, items) is open to people of different companies, and a list room is
// open to everybody with the role.
//
// Frappe's realtime service loads this file for every connection of a site with twob_core, after its own
// handlers. The rooms below replace Frappe's rooms for documents and lists; the right to the document is
// checked as before. Who may see whom is decided by the server (overrides/people.py), not here.

const { get_redis_subscriber } = require("../../frappe/node_utils");

const VISIBLE = "/api/method/frappe.desk.form.load.get_user_info_for_viewers";
const ADDRESS = /[\w.+'-]+@[\w-]+(?:\.[\w-]+)+/g;
const TECHNICAL = ["Administrator", "Guest"];

const list_room = (doctype) => `doctype:${doctype}`;
const doc_room = (doctype, docname) => `doc:${doctype}/${docname}`;
const viewers_room = (doctype, docname) => `open_doc:${doctype}/${docname}`;
const ours = (room) => `twob:${room}`;

function members(nsp, room) {
	const ids = nsp.adapter.rooms.get(ours(room)) || [];
	return [...ids].map((id) => nsp.sockets.get(id)).filter(Boolean);
}

// those of `users` this person may see; without an answer from the server nobody else
async function visible_to(socket, users) {
	const others = users.filter((user) => user !== socket.user);
	if (!others.length) return users;
	let known = [];
	try {
		const res = await socket.frappe_request(VISIBLE, { users: JSON.stringify(others) });
		known = Object.keys((await res.json()).message || {});
	} catch (err) {
		console.warn("twob_core: visible people not checked", err.message);
	}
	return users.filter((user) => user === socket.user || known.includes(user));
}

async function tell_viewers(nsp, doctype, docname) {
	const room = viewers_room(doctype, docname);
	const viewers = members(nsp, room);
	const users = [...new Set(viewers.map((viewer) => viewer.user))];
	await Promise.all(
		viewers.map(async (viewer) => {
			const shown = await visible_to(viewer, users);
			const others = shown.some((user) => user !== viewer.user);
			// a lone viewer hears nothing, unless the others have just left
			if (!others && !viewer.twob_told.has(room)) return;
			others ? viewer.twob_told.add(room) : viewer.twob_told.delete(room);
			viewer.emit("doc_viewers", { doctype, docname, users: shown });
		})
	);
}

function people_in(message) {
	const doc = message?.doc || {};
	const authors = [doc.owner, doc.modified_by].filter(Boolean);
	// a mail has addresses of customers as well; they are no accounts
	const named = message?.key?.includes("communication") ? [] : JSON.stringify(message || {}).match(ADDRESS) || [];
	return [...new Set([...authors, ...named])].filter((name) => !TECHNICAL.includes(name));
}

async function relay(io, { event, message, room, namespace }) {
	if (!room) return;
	const is_list = room.startsWith("doctype:");
	if (!is_list && !room.startsWith("doc:")) return;
	const receivers = members(io.of(`/${namespace}`), room);
	if (is_list) {
		const { user, ...rest } = message || {};
		receivers.forEach((socket) => socket.emit(event, user === socket.user ? message : rest));
		return;
	}
	const people = people_in(message);
	await Promise.all(
		receivers.map(async (socket) => {
			const shown = await visible_to(socket, people);
			if (shown.length === people.length) socket.emit(event, message);
		})
	);
}

let subscriber = null;
function start_relay(io) {
	if (subscriber) return;
	subscriber = get_redis_subscriber();
	subscriber.on("error", (err) => console.warn("twob_core: redis error", err.message));
	subscriber
		.connect()
		.then(() =>
			subscriber.subscribe("events", (text) =>
				relay(io, JSON.parse(text)).catch((err) => console.warn("twob_core: live message not sent", err.message))
			)
		)
		.catch((err) => {
			console.warn("twob_core: live messages not available", err.message);
			subscriber = null; // the next connection tries again
		});
}

module.exports = function twob_handlers(socket) {
	start_relay(socket.nsp.server);
	socket.twob_told = new Set();
	const open = new Map();

	// instead of Frappe's handler for the same event
	const on = (event, handler) => {
		socket.removeAllListeners(event);
		socket.on(event, handler);
	};

	on("doctype_subscribe", (doctype) => {
		socket.has_permission(doctype).then(() => socket.join(ours(list_room(doctype))));
	});
	on("doctype_unsubscribe", (doctype) => socket.leave(ours(list_room(doctype))));

	on("doc_subscribe", (doctype, docname) => {
		socket.has_permission(doctype, docname).then(() => socket.join(ours(doc_room(doctype, docname))));
	});
	on("doc_unsubscribe", (doctype, docname) => socket.leave(ours(doc_room(doctype, docname))));

	on("doc_open", (doctype, docname) => {
		if (!doctype || !docname) return;
		socket.has_permission(doctype, docname).then(() => {
			const room = viewers_room(doctype, docname);
			socket.join(ours(room));
			open.set(room, [doctype, docname]);
			return tell_viewers(socket.nsp, doctype, docname);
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
};
