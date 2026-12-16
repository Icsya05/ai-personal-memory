"""Test standalone signup responses with inert fragments, locally or after publication."""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

path = Path(__file__).resolve().parents[1] / "supabase/verification/index.html"
url = sys.argv[1] if len(sys.argv)>1 else path.as_uri()
success = "#access_token=example&refresh_token=demo&token_type=bearer&type=signup"
cases = [
    (success,"邮箱验证成功"),
    ("#error=access_denied&error_code=otp_expired","链接已使用或已过期"),
    ("?error_code=otp_expired"+success,"链接已使用或已过期"),
    ("#error=unexpected&error_description=example","未能完成邮箱验证"),
    ("#type=signup","拾忆邮箱验证"),
    (success.replace("signup","recovery"),"拾忆邮箱验证"),
    ("","拾忆邮箱验证"),
]
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge",headless=True)
    for width,height in [(320,568),(1440,900)]:
        page=browser.new_page(viewport=dict(width=width,height=height))
        errors=[]
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on("request", lambda r: errors.append("unexpected request") if r.resource_type != "document" else None)
        for suffix,title in cases:
            page.goto("about:blank")
            page.goto(url+suffix,timeout=15000)
            assert page.locator("h1:visible").all_text_contents()==[title], (title, errors)
            assert page.url == url, "authentication parameters left in address bar"
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
        page.close()
    browser.close()
print("PASS 14 signup callback checks on desktop and mobile layouts")
