"""The core's sandboxed Claude driver, prompted for burlesque."""

import _core_bootstrap  # noqa: F401

from rva_calendar_core.drivers.claude_browser import SCRAPE_PROMPT, ClaudeBrowserDriver

BURLESQUE_RULES = """This is a burlesque calendar:
- Include only burlesque, cabaret, or variety shows that include burlesque acts.
- Use only announced dates; never extrapolate a recurring pattern.
- Pick tags from: variety, themed, bingo, festival, immersive, adult, recurring.
- Always try to capture ticket prices: set "cost" to the displayed price string (e.g. "$15", "From $23.18", "$20 adv / $25 door", "Free") and "costValue" to the lowest numeric ticket price in dollars (0 for free, null if unknown).
- When a listing page omits the price or only links to a generic calendar page, follow the event's detail page and its ticket link (such as Eventbrite, Ticket Tailor, Ticketspice, Etix, Zeffy, or Square) to read the ticket price. Use `agent-browser get attr @eN href`, then `agent-browser open <url>`, then `agent-browser wait --load networkidle` before `agent-browser snapshot` so asynchronous ticket-price panels finish loading (and so links with target="_blank" open in the active tab).
- Prefer the direct ticket purchase URL for "url" (falling back to the specific event detail page URL, and only using the general venue calendar URL when neither exists).
- If a secondary detail or ticket page fails to load, hits a login wall or bot check, or is blocked by the domain allowlist, do NOT mark the whole source as blocked — still return the event from the venue page with cost "" and costValue null."""

PROMPT = SCRAPE_PROMPT.replace("{extra_instructions}", BURLESQUE_RULES + "\n\n{extra_instructions}")

driver = ClaudeBrowserDriver(default_timeout=600, prompt_template=PROMPT)
