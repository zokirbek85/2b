// Is the 2B rule for live messages in force? Written to Redis every few seconds and read by
// twob_core/live.py (readiness, monitoring) and health.js. Holds no names of people or documents.

const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { get_redis_subscriber } = require("../../frappe/node_utils");

const KEY = process.env.TWOB_LIVE_STATUS_KEY || "twob:live:status";
const EVERY = 5; // seconds
const FILES = ["handlers.js", "health.js", "server.js", "status.js"]; // live.py computes the same sum
const RECENT = 15 * 60 * 1000;

const status = { guarded: false, rule: false, version: null, started: new Date().toISOString(), failures: {} };
const times = new Map(); // site -> [[time, reason], ...]

function version() {
	const sum = createHash("sha256");
	for (const file of FILES) sum.update(readFileSync(path.join(__dirname, file)));
	return sum.digest("hex");
}

// The reason is one of the fixed texts of the callers, never the text of an error: that may contain data.
function failed(site, reason) {
	console.error(`twob_core live messages: NOT SENT, ${reason} (site ${site || "-"})`);
	const list = times.get(site) || [];
	if (list.length >= 1000) list.shift();
	list.push([Date.now(), reason]);
	times.set(site, list);
}

let client = null;
async function beat() {
	status.failures = {};
	for (const [site, list] of times) {
		const recent = list.filter(([time]) => Date.now() - time < RECENT);
		if (!recent.length) times.delete(site);
		else {
			times.set(site, recent);
			status.failures[site || "-"] = { count: recent.length, last: recent.at(-1)[1] };
		}
	}
	if (client?.isReady) await client.set(KEY, JSON.stringify(status), { EX: EVERY * 4 });
}

function start() {
	if (client) return;
	status.version = version();
	client = get_redis_subscriber();
	client.on("error", () => {}); // without Redis the signal runs out, which means "not ready"
	client.connect().then(beat).catch(() => {});
	setInterval(() => beat().catch(() => {}), EVERY * 1000).unref();
}

module.exports = { KEY, status, failed, start };
