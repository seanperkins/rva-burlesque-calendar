// RVA Burlesque Calendar - App JS

let allEvents = [];
let datedEvents = [];
let tbaEvents = [];
let filteredDated = [];
let filteredTBA = [];
let lastUpdated = null;
let currentMonth = new Date();

const sourceColors = {
    "gallery5": "#d4a574",
    "burlesque-right-meow": "#c2185b",
    "ember": "#7c3aed",
    "ellie-quinn": "#0ea5e9",
    "blue-bee": "#22c55e",
    "dreamhaus": "#ec4899",
    "rva-burlesque-festival": "#dc2626"
};

function el(tag, className, ...children) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.append(...children.filter(Boolean));
    return node;
}

function safeHref(url) {
    if (typeof url !== "string") return null;
    try {
        const parsed = new URL(url);
        return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
    } catch (e) {
        return null;
    }
}

// A missing or unsafe URL renders its content without a link.
function externalLink(url, className, ...children) {
    const href = safeHref(url);
    if (!href) return el("span", className, ...children);
    const link = el("a", className, ...children);
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
}

const eventsList = document.getElementById("events-list");
const eventsCalendar = document.getElementById("events-calendar");
const eventsMap = document.getElementById("events-map");
const mapNoteEl = document.getElementById("map-note");
const filterCost = document.getElementById("filter-cost");
const filterType = document.getElementById("filter-type");
const filterLocation = document.getElementById("filter-location");
const filterTBD = document.getElementById("filter-tbd");
const tbdCountEl = document.getElementById("tbd-toggle-count");
const viewListBtn = document.getElementById("view-list");
const viewCalendarBtn = document.getElementById("view-calendar");
const viewMapBtn = document.getElementById("view-map");
const lastUpdatedEl = document.getElementById("last-updated");
const calMonthEl = document.getElementById("cal-month");
const calDaysEl = document.getElementById("cal-days");
const calPrevBtn = document.getElementById("cal-prev");
const calNextBtn = document.getElementById("cal-next");

const TBD_PREF_KEY = "rvaBurlesqueShowTBD";

function loadTBDPref() {
    try {
        return localStorage.getItem(TBD_PREF_KEY) === "1";
    } catch (e) {
        return false;
    }
}

function saveTBDPref(show) {
    try {
        localStorage.setItem(TBD_PREF_KEY, show ? "1" : "0");
    } catch (e) { /* ignore */ }
}

async function init() {
    try {
        const response = await fetch("data/events.json");
        if (!response.ok) throw new Error(`HTTP ${response.status}: ${response.statusText}`);
        const data = await response.json();

        allEvents = data.events || [];
        datedEvents = allEvents.filter(e => !e.dateTBA && e.date);
        tbaEvents = allEvents.filter(e => e.dateTBA);

        if (data.lastUpdated) {
            lastUpdated = data.lastUpdated;
            const d = new Date(data.lastUpdated);
            lastUpdatedEl.textContent = d.toLocaleDateString("en-US", {
                year: "numeric", month: "short", day: "numeric"
            });
        }

        populateLocationFilter();
        setupSubscribeLink();
        applyFilters();
    } catch (error) {
        console.error("Failed to load events:", error);
        eventsList.replaceChildren(el("p", "no-events", "Failed to load shows. Please try again later."));
    }
}

function populateLocationFilter() {
    const locations = [...new Set(allEvents.map(e => e.location).filter(Boolean))].sort();
    locations.forEach(loc => {
        const option = document.createElement("option");
        option.value = loc;
        option.textContent = loc;
        filterLocation.appendChild(option);
    });
}

const SUBSCRIBE_DISMISS_COOKIE = "rvaBurlesqueSubscribeDismissed";

function setCookie(name, value, days) {
    const expires = new Date(Date.now() + days * 86400000).toUTCString();
    const secure = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${name}=${value}; expires=${expires}; path=/; SameSite=Lax${secure}`;
}

function getCookie(name) {
    const match = document.cookie
        .split("; ")
        .find(row => row.startsWith(name + "="));
    return match ? decodeURIComponent(match.split("=").slice(1).join("=")) : null;
}

function setupSubscribeLink() {
    const subscribeBtn = document.getElementById("subscribe-btn");
    const headerSubscribeBtn = document.getElementById("header-subscribe-btn");
    const copyBtn = document.getElementById("copy-url-btn");
    const hint = document.getElementById("subscribe-hint");
    const section = document.getElementById("subscribe-section");
    const dismissBtn = document.getElementById("subscribe-dismiss");

    let basePath = window.location.pathname;
    if (basePath.endsWith("/")) {
        basePath = basePath.slice(0, -1);
    } else if (basePath.includes(".")) {
        basePath = basePath.replace(/\/[^/]*$/, "");
    }
    const calendarUrl = `${window.location.origin}${basePath}/data/calendar.ics`;
    const webcalUrl = calendarUrl.replace(/^https?:/, "webcal:");

    if (subscribeBtn) subscribeBtn.href = webcalUrl;
    if (headerSubscribeBtn) headerSubscribeBtn.href = webcalUrl;

    if (copyBtn) {
        copyBtn.addEventListener("click", async () => {
            if (navigator.clipboard && navigator.clipboard.writeText) {
                try {
                    await navigator.clipboard.writeText(calendarUrl);
                    hint.textContent = "URL copied! Paste into your calendar app's \"Add by URL\" option.";
                    hint.style.color = "var(--accent)";
                    return;
                } catch (err) { /* fall through */ }
            }
            hint.textContent = calendarUrl;
            hint.style.color = "var(--text-muted)";
        });
    }

    if (section && getCookie(SUBSCRIBE_DISMISS_COOKIE) === "1") {
        section.classList.add("hidden");
    }

    if (dismissBtn && section) {
        dismissBtn.addEventListener("click", () => {
            section.classList.add("hidden");
            setCookie(SUBSCRIBE_DISMISS_COOKIE, "1", 365);
        });
    }
}

function eventMatchesFilters(event, { ignoreTentative = false } = {}) {
    const costFilter = filterCost.value;
    const typeFilter = filterType.value;
    const locationFilter = filterLocation.value;
    const showTBD = filterTBD && filterTBD.checked;

    if (!ignoreTentative && !showTBD && event.tentative) return false;

    const costText = event.cost ? String(event.cost).toLowerCase() : "";
    const isFreeEvent = event.costValue === 0 || costText.includes("free");
    const hasKnownCost = event.costValue != null || costText !== "";

    if (costFilter === "free" && !isFreeEvent) return false;
    if (costFilter === "paid" && (!hasKnownCost || isFreeEvent)) return false;
    if (typeFilter !== "all" && !(event.tags || []).includes(typeFilter)) return false;
    if (locationFilter !== "all" && event.location !== locationFilter) return false;

    return true;
}

const RICHMOND_TZ = "America/New_York";
const DEFAULT_DURATION_MS = 2 * 60 * 60 * 1000;

function addCalendarDays(dateStr, days) {
    const [y, m, d] = dateStr.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

function richmondParts(utcMs) {
    const fmt = new Intl.DateTimeFormat("en-US", {
        timeZone: RICHMOND_TZ,
        year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", second: "2-digit",
        hourCycle: "h23"
    });
    const p = Object.fromEntries(fmt.formatToParts(new Date(utcMs)).map(x => [x.type, x.value]));
    return {
        stamp: `${p.year}${p.month}${p.day}T${p.hour}${p.minute}${p.second}`,
        asUtcMs: Date.UTC(
            Number(p.year), Number(p.month) - 1, Number(p.day),
            Number(p.hour), Number(p.minute), Number(p.second)
        )
    };
}

function richmondWallToUtcMs(dateStr, timeStr, fold = 0) {
    const [y, m, d] = dateStr.split("-").map(Number);
    const [hh, mm, ss = 0] = (timeStr || "00:00:00").split(":").map(Number);
    const wallUtc = Date.UTC(y, m - 1, d, hh, mm, ss);
    const edt = wallUtc + 4 * 3600 * 1000;
    const est = wallUtc + 5 * 3600 * 1000;
    const matches = [];
    if (richmondParts(edt).asUtcMs === wallUtc) matches.push(edt);
    if (richmondParts(est).asUtcMs === wallUtc) matches.push(est);
    if (matches.length === 2) return matches[fold ? 1 : 0];
    if (matches.length === 1) return matches[0];
    return fold ? edt : est;
}

function isFallBackFold(utcMs) {
    return richmondParts(utcMs - 3600 * 1000).stamp === richmondParts(utcMs).stamp;
}

function formatUtcStamp(utcMs) {
    const d = new Date(utcMs);
    const pad = n => String(n).padStart(2, "0");
    return `${d.getUTCFullYear()}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}T${pad(d.getUTCHours())}${pad(d.getUTCMinutes())}${pad(d.getUTCSeconds())}Z`;
}

function resolveEffectiveWindow(event) {
    const startDate = event.date;
    let endDate = event.endDate || null;
    if (!event.startTime) {
        const endDay = endDate || startDate;
        return {
            startUtc: richmondWallToUtcMs(startDate, "00:00:00", 0),
            endUtc: richmondWallToUtcMs(endDay, "23:59:59", 0),
            endDateExclusive: addCalendarDays(endDay, 1)
        };
    }
    const startUtc = richmondWallToUtcMs(startDate, event.startTime, 0);
    let endUtc;
    if (event.endTime) {
        if (event.endTime <= event.startTime && (!endDate || endDate === startDate)) {
            endDate = addCalendarDays(startDate, 1);
        }
        const targetDay = endDate || startDate;
        endUtc = richmondWallToUtcMs(targetDay, event.endTime, 0);
        if (endUtc <= startUtc) {
            endUtc = richmondWallToUtcMs(targetDay, event.endTime, 1);
        }
    } else if (endDate && endDate > startDate) {
        endUtc = richmondWallToUtcMs(endDate, "23:59:59", 0);
    } else {
        endUtc = startUtc + DEFAULT_DURATION_MS;
    }
    return { startUtc, endUtc, endDateExclusive: null };
}

function icsTimeLine(name, utcMs) {
    if (isFallBackFold(utcMs)) {
        return `${name}:${formatUtcStamp(utcMs)}`;
    }
    return `${name};TZID=${RICHMOND_TZ}:${richmondParts(utcMs).stamp}`;
}

function isEventActive(event, nowMs = Date.now()) {
    if (!event || !event.date) return false;
    return resolveEffectiveWindow(event).endUtc >= nowMs;
}

function applyFilters() {
    const nowMs = Date.now();

    filteredDated = datedEvents.filter(event => {
        if (!isEventActive(event, nowMs)) return false;
        return eventMatchesFilters(event);
    });

    filteredDated.sort((a, b) => {
        if (a.date !== b.date) return a.date.localeCompare(b.date);
        return (a.startTime || "").localeCompare(b.startTime || "");
    });

    filteredTBA = tbaEvents.filter(eventMatchesFilters);
    filteredTBA.sort((a, b) => (a.expectedMonth || "").localeCompare(b.expectedMonth || ""));

    updateTBDCount(nowMs);
    renderList();
    renderCalendar();
    if (mapInstance) drawMap();
}

function updateTBDCount(nowMs) {
    if (!tbdCountEl) return;
    if (filterTBD && filterTBD.checked) {
        tbdCountEl.textContent = "";
        return;
    }
    const hidden = datedEvents.filter(event => {
        if (!isEventActive(event, nowMs)) return false;
        if (!event.tentative) return false;
        return eventMatchesFilters(event, { ignoreTentative: true });
    }).length;
    tbdCountEl.textContent = hidden > 0 ? `${hidden} hidden` : "";
}

function formatTimeRange(start, end) {
    if (!start) return "";
    const fmt = (t) => {
        const [h, m] = t.split(":").map(Number);
        const ampm = h >= 12 ? "pm" : "am";
        const hour = h % 12 || 12;
        return m === 0 ? `${hour}${ampm}` : `${hour}:${m.toString().padStart(2, "0")}${ampm}`;
    };
    if (!end) return fmt(start);
    return `${fmt(start)} - ${fmt(end)}`;
}

function formatExpectedMonth(ym) {
    if (!ym) return "Date TBA";
    const [y, m] = ym.split("-").map(Number);
    const d = new Date(y, m - 1, 1);
    return d.toLocaleDateString("en-US", { month: "long", year: "numeric" });
}

function renderEventCard(event) {
    const isTBA = !!event.dateTBA;

    let dateStr;
    if (isTBA) {
        dateStr = `${formatExpectedMonth(event.expectedMonth)} · Date TBA`;
    } else {
        const dateObj = new Date(event.date + "T12:00:00");
        const opts = { weekday: "short", month: "short", day: "numeric" };
        dateStr = dateObj.toLocaleDateString("en-US", opts);
        if (event.endDate && event.endDate !== event.date) {
            const endObj = new Date(event.endDate + "T12:00:00");
            dateStr += " – " + endObj.toLocaleDateString("en-US", opts);
        }
    }

    const date = el("div", "event-date", dateStr);
    if (event.tentative) {
        const flag = el("span", "tentative-flag", "tentative");
        flag.title = event.tentativeReason || "Tentative";
        date.append(flag);
    }

    const timeStr = formatTimeRange(event.startTime, event.endTime);
    const location = event.address
        ? externalLink(
            `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(event.address)}`,
            "", event.location)
        : event.location;

    const tags = (event.tags || []).map(tag =>
        el("span", `tag ${tag.replace(/[^a-z0-9-]/gi, "")}`, tag.replace("-", " ")));
    if (event.registrationStatus && event.registrationStatus !== "unknown") {
        tags.push(el("span", `registration-status ${event.registrationStatus}`, event.registrationStatus));
    }

    const card = el("article", event.tentative ? "event-card tentative" : "event-card",
        el("div", "event-header", date, isTBA ? null : calendarMenu(event)),
        el("h2", "event-title", externalLink(event.url, "", event.title)),
        el("div", "event-meta",
            timeStr && el("span", "event-time", timeStr),
            el("span", "event-location", location),
            event.cost && el("span", "event-cost", event.cost)),
        event.description && el("p", "event-description", event.description),
        el("div", "event-tags", ...tags));
    card.style.borderLeftColor = sourceColors[event.source] || "var(--wine)";
    return card;
}

function calendarMenu(event) {
    const menu = el("div", "calendar-menu");
    menu.setAttribute("role", "menu");

    const google = externalLink(getGoogleCalendarUrl(event), "", "Google Calendar");
    google.setAttribute("role", "menuitem");
    const download = el("button", "", "Download ICS");
    download.setAttribute("role", "menuitem");
    download.addEventListener("click", () => downloadEventICS(event));
    menu.append(google, download);

    const icon = el("span", "", "\u{1F4C5}");
    icon.setAttribute("aria-hidden", "true");
    const toggle = el("button", "add-to-cal", icon, el("span", "add-to-cal-text", "Add to Calendar"));
    toggle.setAttribute("aria-label", "Add to calendar options");
    toggle.addEventListener("click", () => toggleCalendarMenu(menu));

    return el("div", "add-to-cal-wrapper", toggle, menu);
}

function renderList() {
    if (filteredDated.length === 0 && filteredTBA.length === 0) {
        eventsList.replaceChildren(el("p", "no-events", "No upcoming shows match your filters."));
        return;
    }

    const cards = filteredDated.map(renderEventCard);
    if (filteredTBA.length > 0) {
        cards.push(el("h3", "section-heading", "Date entirely unknown"), ...filteredTBA.map(renderEventCard));
    }
    eventsList.replaceChildren(...cards);
}

function foldICSLine(line) {
    const encoder = new TextEncoder();
    const maxOctets = 75;
    if (encoder.encode(line).length <= maxOctets) return line;
    const out = [];
    let current = "";
    let octets = 0;
    for (const ch of line) {
        const len = encoder.encode(ch).length;
        if (octets + len > maxOctets && current) {
            out.push(current);
            current = " " + ch;
            octets = 1 + len;
        } else {
            current += ch;
            octets += len;
        }
    }
    if (current) out.push(current);
    return out.join("\r\n");
}

function formatSummaryTitle(event) {
    const cancelled = event.status === "cancelled";
    const base = event.title || "";
    const withCancel = cancelled && !base.toUpperCase().startsWith("[CANCELLED]")
        ? `[CANCELLED] ${base}`
        : base;
    return event.tentative ? `${withCancel} (tentative)` : withCancel;
}

function generateICS(event) {
    const escapeICS = (s) => !s ? "" : String(s)
        .replace(/[\r\u0085\u2028\u2029]/g, "\n")
        .replace(/\\/g, "\\\\")
        .replace(/;/g, "\\;")
        .replace(/,/g, "\\,")
        .replace(/\n/g, "\\n");

    const win = resolveEffectiveWindow(event);
    const stampMs = (typeof lastUpdated === "string" && !Number.isNaN(Date.parse(lastUpdated)))
        ? Date.parse(lastUpdated)
        : win.startUtc;
    const lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//RVA Burlesque//Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        foldICSLine(`UID:${event.date}-${(event.startTime || "0000").replace(":", "")}-${event.source}@rvaburlesque`),
        `DTSTAMP:${formatUtcStamp(stampMs)}`
    ];

    if (!event.startTime) {
        lines.push(`DTSTART;VALUE=DATE:${event.date.replace(/-/g, "")}`);
        lines.push(`DTEND;VALUE=DATE:${win.endDateExclusive.replace(/-/g, "")}`);
    } else {
        lines.push(icsTimeLine("DTSTART", win.startUtc));
        lines.push(icsTimeLine("DTEND", win.endUtc));
    }

    if (event.status === "cancelled") {
        lines.push("STATUS:CANCELLED");
    }

    const location = event.address ? `${event.location}, ${event.address}` : event.location;
    const url = safeHref(event.url);
    const description = [
        event.tentative ? "[Tentative date — confirm with venue]" : "",
        event.description,
        event.cost ? `Cost: ${event.cost}` : "",
        url ? `Info: ${url}` : ""
    ].filter(Boolean).join("\n\n");

    lines.push(foldICSLine(`SUMMARY:${escapeICS(formatSummaryTitle(event))}`));
    if (location) lines.push(foldICSLine(`LOCATION:${escapeICS(location)}`));
    if (description) lines.push(foldICSLine(`DESCRIPTION:${escapeICS(description)}`));
    if (url) lines.push(foldICSLine(`URL:${url}`));
    lines.push("END:VEVENT", "END:VCALENDAR");

    return lines.join("\r\n");
}

function getGoogleCalendarUrl(event) {
    const win = resolveEffectiveWindow(event);
    const dates = event.startTime
        ? `${formatUtcStamp(win.startUtc)}/${formatUtcStamp(win.endUtc)}`
        : `${event.date.replace(/-/g, "")}/${win.endDateExclusive.replace(/-/g, "")}`;

    const location = event.address ? `${event.location}, ${event.address}` : event.location;
    const url = safeHref(event.url);
    const details = [
        event.tentative ? "[Tentative date — confirm with venue]" : "",
        event.description,
        event.cost ? `Cost: ${event.cost}` : "",
        url ? `Info: ${url}` : ""
    ].filter(Boolean).join("\n\n");

    const params = new URLSearchParams({
        action: "TEMPLATE",
        text: formatSummaryTitle(event),
        dates,
        ctz: RICHMOND_TZ,
        location: location || "",
        details
    });

    return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

function closeCalendarMenus() {
    document.querySelectorAll(".calendar-menu.open").forEach(m => m.classList.remove("open"));
}

function toggleCalendarMenu(menu) {
    const isOpen = menu.classList.contains("open");
    closeCalendarMenus();
    if (!isOpen) menu.classList.add("open");
}

document.addEventListener("click", (e) => {
    if (!e.target.closest(".add-to-cal-wrapper")) closeCalendarMenus();
});

function downloadEventICS(event) {
    closeCalendarMenus();

    const icsContent = generateICS(event);
    const blob = new Blob([icsContent], { type: "text/calendar;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const safeTitle = event.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").substring(0, 50);
    const filename = `${event.date}-${safeTitle}.ics`;

    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}

function calendarEntry(event) {
    const label = (event.location || "").split(/[\s(]/)[0];
    const entry = externalLink(event.url, event.tentative ? "cal-event tentative" : "cal-event", label);
    entry.title = event.title;
    if (!event.tentative) entry.style.background = sourceColors[event.source] || "var(--wine)";
    return entry;
}

function calendarDay(day, className, ...entries) {
    return el("div", className, el("span", "cal-day-num", String(day)), ...entries);
}

function renderCalendar() {
    const year = currentMonth.getFullYear();
    const month = currentMonth.getMonth();

    calMonthEl.textContent = currentMonth.toLocaleDateString("en-US", { month: "long", year: "numeric" });

    const firstDay = new Date(year, month, 1);
    const lastDay = new Date(year, month + 1, 0);
    const startPad = firstDay.getDay();
    const totalDays = lastDay.getDate();

    const today = new Date();
    const todayStr = today.toISOString().split("T")[0];

    const monthEvents = {};
    filteredDated.forEach(event => {
        const start = new Date(event.date + "T12:00:00");
        const end = new Date((event.endDate || event.date) + "T12:00:00");
        for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
            if (d.getFullYear() === year && d.getMonth() === month) {
                const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
                if (!monthEvents[key]) monthEvents[key] = [];
                monthEvents[key].push(event);
            }
        }
    });

    const cells = [];
    const prevMonth = new Date(year, month, 0);
    for (let i = startPad - 1; i >= 0; i--) {
        cells.push(calendarDay(prevMonth.getDate() - i, "cal-day other-month"));
    }

    for (let day = 1; day <= totalDays; day++) {
        const dateStr = `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
        const dayEvents = monthEvents[dateStr] || [];
        const entries = dayEvents.slice(0, 2).map(calendarEntry);
        if (dayEvents.length > 2) {
            const more = el("div", "cal-event", `+${dayEvents.length - 2} more`);
            more.style.background = "#666";
            entries.push(more);
        }
        cells.push(calendarDay(day, dateStr === todayStr ? "cal-day today" : "cal-day", ...entries));
    }

    const endPad = (7 - ((startPad + totalDays) % 7)) % 7;
    for (let day = 1; day <= endPad; day++) {
        cells.push(calendarDay(day, "cal-day other-month"));
    }

    calDaysEl.replaceChildren(...cells);
}

// --- Map view ---
let leafletLoadPromise = null;
let venueCoordsPromise = null;
let venueCoords = null;
let mapInstance = null;
let mapMarkers = [];

function loadLeaflet() {
    if (window.L) return Promise.resolve();
    if (leafletLoadPromise) return leafletLoadPromise;
    leafletLoadPromise = new Promise((resolve, reject) => {
        const s = document.createElement("script");
        s.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
        s.integrity = "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=";
        s.crossOrigin = "";
        s.onload = () => resolve();
        s.onerror = () => reject(new Error("Failed to load Leaflet"));
        document.head.appendChild(s);
    });
    return leafletLoadPromise;
}

function loadVenueCoords() {
    if (venueCoords) return Promise.resolve(venueCoords);
    if (venueCoordsPromise) return venueCoordsPromise;
    venueCoordsPromise = fetch("data/venues.json")
        .then(r => (r.ok ? r.json() : {}))
        .then(data => { venueCoords = data || {}; return venueCoords; })
        .catch(() => { venueCoords = {}; return venueCoords; });
    return venueCoordsPromise;
}

function venueKey(event) {
    const addr = event.address || "";
    if (!addr) return null;
    return addr.replace(/&#8217;/g, "’").trim().replace(/  +/g, " ");
}

function groupEventsByVenue(events) {
    const groups = {};
    events.forEach(ev => {
        const key = venueKey(ev);
        if (!key) return;
        if (!groups[key]) {
            groups[key] = { key, address: ev.address, location: ev.location, events: [] };
        }
        groups[key].events.push(ev);
    });
    return Object.values(groups);
}

function renderMap() {
    if (!mapNoteEl) return;
    mapNoteEl.textContent = "Loading map…";
    Promise.all([loadLeaflet(), loadVenueCoords()])
        .then(drawMap)
        .catch(err => {
            mapNoteEl.textContent = `Could not load map: ${err.message}`;
        });
}

function drawMap() {
    if (!window.L) return;

    if (!mapInstance) {
        mapInstance = L.map("map", { scrollWheelZoom: false }).setView([37.5407, -77.436], 12);
        L.tileLayer("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", {
            maxZoom: 19,
            subdomains: "abcd",
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions" target="_blank" rel="noopener noreferrer">CARTO</a>'
        }).addTo(mapInstance);
    }

    mapMarkers.forEach(m => mapInstance.removeLayer(m));
    mapMarkers = [];

    const groups = groupEventsByVenue(filteredDated);
    const bounds = [];
    const missing = [];

    groups.forEach(group => {
        const coords = venueCoords[group.key];
        if (!coords || coords.lat == null || coords.lng == null) {
            missing.push(group);
            return;
        }
        const marker = L.marker([coords.lat, coords.lng]).addTo(mapInstance);
        marker.bindPopup(buildVenuePopup(group), { maxWidth: 320, autoPan: true });
        mapMarkers.push(marker);
        bounds.push([coords.lat, coords.lng]);
    });

    if (bounds.length === 1) {
        mapInstance.setView(bounds[0], 13);
    } else if (bounds.length > 1) {
        mapInstance.fitBounds(bounds, { padding: [40, 40], maxZoom: 13 });
    }

    const msg = [];
    if (groups.length === 0) {
        msg.push("No mappable events match your filters.");
    } else if (bounds.length === 0) {
        msg.push("None of the matching events have geocoded venues yet.");
    } else if (missing.length > 0) {
        const names = missing.map(g => g.location || g.address).join(", ");
        msg.push(`${missing.length} venue(s) not yet on the map: ${names}`);
    }
    mapNoteEl.textContent = msg.join(" ");

    setTimeout(() => mapInstance.invalidateSize(), 0);
}

function buildVenuePopup(group) {
    const root = document.createElement("div");
    root.className = "map-popup";

    const heading = document.createElement("h4");
    heading.className = "map-popup-title";
    heading.textContent = group.location || group.address;
    root.appendChild(heading);

    if (group.address && group.location) {
        const addr = document.createElement("div");
        addr.className = "map-popup-address";
        addr.textContent = group.address;
        root.appendChild(addr);
    }

    const list = document.createElement("ul");
    list.className = "map-popup-events";
    group.events
        .slice()
        .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0))
        .slice(0, 6)
        .forEach(ev => {
            const li = document.createElement("li");
            if (ev.tentative) li.classList.add("tentative");
            const when = document.createElement("span");
            when.className = "map-popup-when";
            const dateObj = new Date(ev.date + "T12:00:00");
            const dateStr = dateObj.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
            when.textContent = dateStr + (ev.startTime ? ` · ${formatTimeRange(ev.startTime, ev.endTime).split(" - ")[0]}` : "");
            const titleNode = externalLink(ev.url, "", ev.title);
            li.appendChild(when);
            li.appendChild(document.createTextNode(" — "));
            li.appendChild(titleNode);
            list.appendChild(li);
        });
    root.appendChild(list);

    if (group.events.length > 6) {
        const more = document.createElement("div");
        more.className = "map-popup-more";
        more.textContent = `+ ${group.events.length - 6} more`;
        root.appendChild(more);
    }
    return root;
}

filterCost.addEventListener("change", applyFilters);
filterType.addEventListener("change", applyFilters);
filterLocation.addEventListener("change", applyFilters);

if (filterTBD) {
    filterTBD.checked = loadTBDPref();
    filterTBD.addEventListener("change", () => {
        saveTBDPref(filterTBD.checked);
        applyFilters();
    });
}

function setActiveView(view) {
    const buttons = [
        { btn: viewListBtn, panel: eventsList, name: "list" },
        { btn: viewCalendarBtn, panel: eventsCalendar, name: "calendar" },
        { btn: viewMapBtn, panel: eventsMap, name: "map" },
    ];
    buttons.forEach(({ btn, panel, name }) => {
        const active = name === view;
        if (btn) {
            btn.classList.toggle("active", active);
            btn.setAttribute("aria-selected", active ? "true" : "false");
        }
        if (panel) panel.classList.toggle("hidden", !active);
    });
    if (view === "map") renderMap();
}

viewListBtn.addEventListener("click", () => setActiveView("list"));
viewCalendarBtn.addEventListener("click", () => setActiveView("calendar"));
if (viewMapBtn) viewMapBtn.addEventListener("click", () => setActiveView("map"));

calPrevBtn.addEventListener("click", () => {
    currentMonth.setMonth(currentMonth.getMonth() - 1);
    renderCalendar();
});

calNextBtn.addEventListener("click", () => {
    currentMonth.setMonth(currentMonth.getMonth() + 1);
    renderCalendar();
});

init();
