"""The core's sandboxed Claude driver, prompted for burlesque."""

import _core_bootstrap  # noqa: F401

from rva_calendar_core.drivers.claude_browser import SCRAPE_PROMPT, ClaudeBrowserDriver

BURLESQUE_RULES = """This is a burlesque calendar:
- Include only burlesque, cabaret, or variety shows that include burlesque acts.
- Use only announced dates; never extrapolate a recurring pattern.
- Pick tags from: variety, themed, bingo, festival, immersive, adult, recurring."""

PROMPT = SCRAPE_PROMPT.replace("{extra_instructions}", BURLESQUE_RULES + "\n\n{extra_instructions}")

driver = ClaudeBrowserDriver(default_timeout=600, prompt_template=PROMPT)
