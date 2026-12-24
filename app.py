import os
import json
import asyncio
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timezone, timedelta
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel
from playwright.async_api import async_playwright

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HISTORY_FILE = os.path.join(BASE_DIR, "comment_history.json")
KST = timezone(timedelta(hours=9))

GOOGLE_SHEET_WEBHOOK_URL = os.getenv(
    "GOOGLE_SHEET_WEBHOOK_URL",
    "https://script.google.com/macros/s/AKfycbxDETSeY_jE1a7WIAGw_oyYUsjDz7vBKI_r9wVQ5Xnp5_ftGi1MMjAmYSpIyvMUHG1r/exec"
)

META_ACCESS_TOKEN = os.getenv(
    "META_ACCESS_TOKEN",
    "EAARZCr1VmbggBTHdj9AuoTcTgirSZCS5V5vI8AORckZBupfHFQbuRy9ZCvFJSzH16IJPNrhZBn1jY5XwyxLSHyBf4boWCXVM0wyB7VkAANL32LZBZC5OPtiGfoOZAYZCjdRNADyWn8rki3eXXCZBGGtfbumvgBczBXaGvIl9f9v92d05nL02I3OjPShZCfQWlXA9VHo9xtcMPA2H70ZCB8h5PfkKpjZCuFaFsV1GDrfnZCuBvwR0ZCtO3VziRrZBNNZAEfYvPRAhZBcygu2ZCnJ937QltqOw99v"
)
META_AD_ACCOUNT_ID = os.getenv("META_AD_ACCOUNT_ID", "1363134018754563")

MAX_ADS_CAPACITY = 300

AD_CACHE = {
    "last_updated": None,
    "error_msg": None,
    "ads": []
}

ACCOUNTS = {
    "acc_1": {"name": "오미영 (50대/여) @miyoung_700320", "state_file": os.path.join(BASE_DIR, "state_omiyoung.json")},
    "acc_2": {"name": "황지석 (30대/남) @jetlagrock_92", "state_file": os.path.join(BASE_DIR, "state_hwang.json")},
    "acc_3": {"name": "김현지 (20대/여) @hyunji_kim90", "state_file": os.path.join(BASE_DIR, "state_kim_hj.json")},
    "acc_4": {"name": "김일미 (30대/여) @ahauzii92", "state_file": os.path.join(BASE_DIR, "state_kim_im.json")},
    "acc_5": {"name": "이상훈 (30대/남) @c00kie.baker", "state_file": os.path.join(BASE_DIR, "state_lee_sh.json")}
}

class CommentRequest(BaseModel):
    account_id: str
    post_url: str
    comment_text: str

class DeleteRequest(BaseModel):
    account_id: str
    post_url: str
    comment_text: str

def parse_created_at(created_at_str):
    s = str(created_at_str or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%a %b %d %Y %H:%M:%S"):
        try:
            length = 19 if fmt.startswith("%Y") else 24
            return datetime.strptime(s[:length].strip(), fmt).replace(tzinfo=KST)
        except Exception:
            pass
    return None

def load_history():
    if GOOGLE_SHEET_WEBHOOK_URL and GOOGLE_SHEET_WEBHOOK_URL.startswith("http"):
        try:
            req = urllib.request.Request(GOOGLE_SHEET_WEBHOOK_URL, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as res:
                data = json.loads(res.read().decode("utf-8"))
                if isinstance(data, list):
                    return data
        except Exception as e:
            print(f"[Google Sheet Load Error] {e}")

    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

def append_record_to_storage(record):
    local_list = []
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                local_list = json.load(f)
        except Exception:
            local_list = []
    local_list.append(record)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(local_list, f, ensure_ascii=False, indent=2)

    if GOOGLE_SHEET_WEBHOOK_URL and GOOGLE_SHEET_WEBHOOK_URL.startswith("http"):
        try:
            payload = json.dumps(record).encode("utf-8")
            req = urllib.request.Request(
                GOOGLE_SHEET_WEBHOOK_URL,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
            )
            urllib.request.urlopen(req, timeout=10).read()
        except Exception as e:
            print(f"[Google Sheet Save Error] {e}")

def delete_record_from_storage(post_url, comment_text):
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                local_list = json.load(f)
            local_list = [h for h in local_list if not (h.get("post_url") == post_url and h.get("comment_text") == comment_text)]
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(local_list, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    if GOOGLE_SHEET_WEBHOOK_URL and GOOGLE_SHEET_WEBHOOK_URL.startswith("http"):
        try:
            payload = json.dumps({"action": "delete", "post_url": post_url, "comment_text": comment_text}).encode("utf-8")
            req = urllib.request.Request(
                GOOGLE_SHEET_WEBHOOK_URL,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
            )
            urllib.request.urlopen(req, timeout=10).read()
        except Exception as e:
            print(f"[Google Sheet Delete Error] {e}")

def fetch_meta_wm_ads():
    base_url = f"https://graph.facebook.com/v19.0/act_{META_AD_ACCOUNT_ID}/ads"
    params = {
        "fields": "id,name,status,effective_status,created_time,creative{id,name,instagram_permalink_url,effective_object_story_id,thumbnail_url,image_url},campaign{id,name,effective_status},adset{id,name,effective_status}",
        "filtering": json.dumps([
            {"field": "effective_status", "operator": "IN", "value": ["ACTIVE"]}
        ]),
        "limit": "200",
        "access_token": META_ACCESS_TOKEN
    }

    next_url = f"{base_url}?{urllib.parse.urlencode(params)}"
    fetched_ads = []
    page_count = 0
    AD_CACHE["error_msg"] = None

    while next_url and page_count < 10:
        page_count += 1
        req = urllib.request.Request(next_url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=15) as res:
                data = json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            if "expired" in err_body or "OAuthException" in err_body:
                AD_CACHE["error_msg"] = "⚠️ Meta 액세스 토큰이 만료되었습니다. 새 토큰을 발급받아 업데이트해주세요."
            else:
                AD_CACHE["error_msg"] = f"⚠️ Meta API 오류 ({e.code}): 토큰이나 권한을 확인해주세요."
            return AD_CACHE["ads"]
        except Exception as e:
            AD_CACHE["error_msg"] = f"⚠️ 통신 오류: {str(e)}"
            return AD_CACHE["ads"]

        raw_items = data.get("data", [])
        if not raw_items:
            break

        for item in raw_items:
            camp = item.get("campaign", {})
            adset = item.get("adset", {})
            camp_name = camp.get("name", "")

            if "WM" not in camp_name.upper():
                continue

            if item.get("effective_status") != "ACTIVE":
                continue
            if camp.get("effective_status") and camp.get("effective_status") != "ACTIVE":
                continue
            if adset.get("effective_status") and adset.get("effective_status") != "ACTIVE":
                continue

            creative = item.get("creative", {})
            post_url = creative.get("instagram_permalink_url", "")

            if not post_url and creative.get("effective_object_story_id"):
                story_id = creative.get("effective_object_story_id")
                if "_" in story_id:
                    media_id = story_id.split("_")[1]
                    post_url = f"https://www.instagram.com/p/{media_id}/"

            if not post_url:
                continue

            thumbnail = creative.get("thumbnail_url") or creative.get("image_url") or ""

            fetched_ads.append({
                "ad_id": item.get("id"),
                "ad_name": item.get("name"),
                "campaign_name": camp_name,
                "post_url": post_url,
                "thumbnail_url": thumbnail,
                "created_time": item.get("created_time", "")
            })

        paging = data.get("paging", {})
        next_url = paging.get("next")

    fetched_ads.sort(key=lambda x: x.get("created_time", ""), reverse=True)

    seen_urls = set()
    unique_active_ads = []
    for ad in fetched_ads:
        if ad["post_url"] not in seen_urls:
            seen_urls.add(ad["post_url"])
            unique_active_ads.append(ad)

    AD_CACHE["ads"] = unique_active_ads[:MAX_ADS_CAPACITY]
    AD_CACHE["last_updated"] = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    return AD_CACHE["ads"]

async def schedule_ad_sync_loop():
    while True:
        try:
            fetch_meta_wm_ads()
        except Exception as e:
            print(f"[Auto Sync Error] {e}")
        await asyncio.sleep(5 * 3600)

@app.on_event("startup")
async def startup_event():
    fetch_meta_wm_ads()
    asyncio.create_task(schedule_ad_sync_loop())

@app.get("/", response_class=HTMLResponse)
def get_dashboard():
    html_file = os.path.join(BASE_DIR, "index.html")
    if os.path.exists(html_file):
        with open(html_file, "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>index.html 파일을 찾을 수 없습니다.</h1>"

@app.get("/debug-screen")
def get_debug_screen():
    debug_path = os.path.join(BASE_DIR, "debug_error.png")
    if os.path.exists(debug_path):
        return FileResponse(debug_path, media_type="image/png")
    return HTMLResponse("<h3>아직 캡처된 화면이 없습니다.</h3>")

@app.get("/api/accounts")
def get_accounts():
    return [{"id": k, "name": v["name"]} for k, v in ACCOUNTS.items()]

@app.get("/api/meta-ads")
def get_meta_ads():
    if not AD_CACHE["ads"] and not AD_CACHE["error_msg"]:
        fetch_meta_wm_ads()
    return {
        "last_updated": AD_CACHE["last_updated"],
        "error_msg": AD_CACHE["error_msg"],
        "count": len(AD_CACHE["ads"]),
        "ads": AD_CACHE["ads"]
    }

@app.post("/api/meta-ads/refresh")
def refresh_meta_ads():
    ads = fetch_meta_wm_ads()
    return {
        "status": "success",
        "last_updated": AD_CACHE["last_updated"],
        "error_msg": AD_CACHE["error_msg"],
        "count": len(ads),
        "ads": ads
    }

@app.get("/api/history")
def get_history_summary():
    history = load_history()
    now_kst = datetime.now(KST)
    today_date = now_kst.date()
    cutoff_60d = now_kst - timedelta(days=60)

    total_counts = {k: 0 for k in ACCOUNTS.keys()}
    today_counts = {k: 0 for k in ACCOUNTS.keys()}
    recent_60d_history = []

    for item in history:
        acc = item.get("account_id")
        created_at = item.get("created_at", "")
        dt = parse_created_at(created_at)

        if acc in total_counts:
            total_counts[acc] += 1
            if dt and dt.date() == today_date:
                today_counts[acc] += 1

        if dt is None or dt >= cutoff_60d:
            recent_60d_history.append(item)

    recent_60d_history.sort(
        key=lambda x: parse_created_at(x.get("created_at", "")) or datetime.min.replace(tzinfo=KST),
        reverse=True
    )

    return {
        "total_counts": total_counts,
        "today_counts": today_counts,
        "history": recent_60d_history
    }

@app.post("/api/comment")
async def send_comment(req: CommentRequest):
    if req.account_id not in ACCOUNTS:
        raise HTTPException(status_code=400, detail="존재하지 않는 계정입니다.")

    acc_info = ACCOUNTS[req.account_id]
    state_file = acc_info["state_file"]

    if not os.path.exists(state_file):
        raise HTTPException(status_code=400, detail=f"[{acc_info['name']}] 세션 파일({os.path.basename(state_file)})을 찾을 수 없습니다.")

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled", "--disable-gpu"]
            )
            context = await browser.new_context(
                storage_state=state_file,
                viewport={"width": 1440, "height": 900},
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
            page = await context.new_page()
            await page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            try:
                await page.goto(req.post_url, wait_until="networkidle", timeout=30000)
                await asyncio.sleep(3)

                for sel in ["svg[aria-label='닫기']", "button:has-text('닫기')", "button:has-text('나중에 하기')", "button:has-text('Not Now')"]:
                    btn = page.locator(sel)
                    if await btn.count() > 0:
                        try:
                            await btn.first.click(timeout=1500)
                            await asyncio.sleep(1)
                        except Exception:
                            pass

                icons = page.locator("svg[aria-label*='댓글'], svg[aria-label*='Comment']").locator("..")
                if await icons.count() > 0:
                    try:
                        await icons.first.click(timeout=2000)
                        await asyncio.sleep(2)
                    except Exception:
                        pass

                box = page.locator("textarea, div[role='textbox']")
                if await box.count() == 0:
                    debug_img = os.path.join(BASE_DIR, "debug_error.png")
                    await page.screenshot(path=debug_img, full_page=True)
                    raise HTTPException(status_code=400, detail="댓글 창을 찾지 못했습니다. /debug-screen 에서 확인하세요.")

                target = box.first
                await target.click()
                await asyncio.sleep(1)
                await target.fill(req.comment_text)
                await asyncio.sleep(1)

                post_btn = page.locator("div[role='button']:has-text('게시'), button:has-text('게시')")
                if await post_btn.count() > 0 and await post_btn.first.is_visible():
                    await post_btn.first.click()
                else:
                    await page.keyboard.press("Enter")

                await asyncio.sleep(4)

                now_kst = datetime.now(KST)
                new_record = {
                    "id": int(now_kst.timestamp() * 1000),
                    "account_id": req.account_id,
                    "account_name": acc_info["name"],
                    "post_url": req.post_url,
                    "comment_text": req.comment_text,
                    "created_at": now_kst.strftime("%Y-%m-%d %H:%M:%S")
                }
                append_record_to_storage(new_record)
            finally:
                await context.close()
                await browser.close()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"서버 실행 오류: {str(e)}")

    return {"status": "success", "message": f"{acc_info['name']} 댓글 작성이 완료되었습니다!", "record": new_record}

@app.post("/api/delete-comment")
async def delete_comment(req: DeleteRequest):
    if req.account_id not in ACCOUNTS:
        raise HTTPException(status_code=400, detail="존재하지 않는 계정입니다.")

    acc_info = ACCOUNTS[req.account_id]
    state_file = acc_info["state_file"]
    if not os.path.exists(state_file):
        raise HTTPException(status_code=400, detail="세션 파일이 없습니다.")

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
            context = await browser.new_context(storage_state=state_file, viewport={"width": 1440, "height": 900})
            page = await context.new_page()
            try:
                await page.goto(req.post_url, wait_until="networkidle", timeout=30000)
                await asyncio.sleep(3)

                comment_node = page.locator(f"span:has-text('{req.comment_text}')").first
                if await comment_node.count() == 0:
                    raise HTTPException(status_code=404, detail="해당 댓글을 게시물에서 찾을 수 없습니다.")

                await comment_node.hover()
                await asyncio.sleep(1)

                more_btn = comment_node.locator("xpath=ancestor::ul | ancestor::li | ancestor::div[contains(@role, 'button')]").locator("svg[aria-label*='옵션'], svg[aria-label*='More'], svg[aria-label*='더보기']").first
                if await more_btn.count() > 0:
                    await more_btn.click()
                else:
                    await page.locator("svg[aria-label*='옵션'], svg[aria-label*='More'], svg[aria-label*='더보기']").first.click()
                await asyncio.sleep(1)

                delete_btn = page.locator("button:has-text('삭제'), div[role='button']:has-text('삭제')")
                if await delete_btn.count() > 0:
                    await delete_btn.first.click()
                    await asyncio.sleep(2)
                else:
                    raise HTTPException(status_code=400, detail="삭제 메뉴를 누르지 못했습니다.")

                delete_record_from_storage(req.post_url, req.comment_text)
            finally:
                await context.close()
                await browser.close()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"삭제 실패: {str(e)}")

    return {"status": "success", "message": "댓글이 삭제되었습니다."}
