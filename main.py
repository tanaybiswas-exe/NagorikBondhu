import os
import json
import math
import random
from datetime import datetime
from urllib import request as urllib_request
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()

DEFAULT_NEON_URL = "postgresql://neondb_owner:npg_IKCmYNoWdF47@ep-wild-smoke-be5euaix-pooler.c-9.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
DEFAULT_GEMINI_KEY = "AQ.Ab8RN6L8G5ndW0OJdC33lZhHl7Ri4E2VOQuj11h2COPRgtp3qQ"

DATABASE_URL = os.getenv("DATABASE_URL") or DEFAULT_NEON_URL
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or DEFAULT_GEMINI_KEY

app = FastAPI(title="নাগরিক বন্ধু (NagorikBondhu) - CivicSphere AI")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def get_db():
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def log_audit(actor: str, action: str, target_id: str):
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO audit_logs (actor, action, target_id, created_at) VALUES (%s, %s, %s, %s)",
            (actor, action, target_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
        conn.commit()
        cur.close()
        conn.close()
    except Exception:
        pass


def call_ai_text(prompt: str, system_instruction: str = "") -> str | None:
    if not GEMINI_API_KEY:
        return None
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.25, "maxOutputTokens": 900}
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        req = urllib_request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib_request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts and parts[0].get("text"):
                    return parts[0]["text"].strip()
    except Exception:
        return None
    return None


SCHEDULE_RATES = {
    "bituminous_carpeting_sqm": {
        "name": "২৫মিমি বিটুমিনাস কার্পেটিং (প্রতি বর্গমিটার)",
        "lged": 890.0,
        "pwd": 920.0,
        "unit": "m²"
    },
    "brick_flat_soling_sqm": {
        "name": "১ম শ্রেণির ইটের সলিং (Brick Soling - প্রতি বর্গমিটার)",
        "lged": 680.0,
        "pwd": 710.0,
        "unit": "m²"
    },
    "rcc_concrete_cum": {
        "name": "আরসিসি ঢালাই কাজ (RCC 1:2:4 - প্রতি ঘনমিটার)",
        "lged": 11500.0,
        "pwd": 11900.0,
        "unit": "m³"
    },
    "ms_rebar_kg": {
        "name": "৬০-গ্রেড এমএস রড (MS Rebar - প্রতি কেজি)",
        "lged": 96.0,
        "pwd": 98.5,
        "unit": "kg"
    },
    "earthwork_cum": {
        "name": "মাটি খনন কাজ (Earthwork - প্রতি ঘনমিটার)",
        "lged": 320.0,
        "pwd": 340.0,
        "unit": "m³"
    }
}


def compute_boq_audit_data(project_name: str, agency: str, allocated_budget: float, raw_items: list, updated_by: str = "Admin", updated_at: str = ""):
    agency_key = (agency or "LGED").strip().lower()
    if agency_key not in ("lged", "pwd"):
        agency_key = "lged"

    total_benchmark = 0.0
    total_quoted = 0.0
    evaluated = []

    for it in raw_items:
        code = it.get("item_code")
        qty = float(it.get("quantity") or 0)
        quoted_unit_rate = float(it.get("quoted_unit_rate") or 0)
        meta = SCHEDULE_RATES.get(code, {"name": code, "lged": quoted_unit_rate, "pwd": quoted_unit_rate, "unit": "unit"})
        std_rate = float(meta[agency_key])
        bench_sub = qty * std_rate
        quote_sub = qty * quoted_unit_rate
        total_benchmark += bench_sub
        total_quoted += quote_sub
        var_pct = ((quoted_unit_rate - std_rate) / std_rate) * 100.0 if std_rate > 0 else 0.0

        flag = "স্বাভাবিক (Normal)"
        if var_pct > 15.0:
            flag = "উচ্চ ঝুঁকি: অতিরিক্ত দর (+15% এর বেশি)"
        elif var_pct < -15.0:
            flag = "সতর্কতা: অস্বাভাবিক কম দর (মানহানির ঝুঁকি)"

        evaluated.append({
            "item_code": code,
            "name": meta["name"],
            "unit": meta["unit"],
            "quantity": qty,
            "standard_rate": std_rate,
            "quoted_rate": quoted_unit_rate,
            "benchmark_subtotal": round(bench_sub, 2),
            "quoted_subtotal": round(quote_sub, 2),
            "rate_variance_pct": round(var_pct, 1),
            "flag": flag
        })

    sched_var_pct = ((total_quoted - total_benchmark) / total_benchmark) * 100.0 if total_benchmark > 0 else 0.0
    budget_var_pct = ((total_quoted - allocated_budget) / allocated_budget) * 100.0 if allocated_budget > 0 else 0.0

    return {
        "project_name": project_name,
        "agency": agency_key.upper(),
        "updated_by": updated_by,
        "updated_at": updated_at,
        "matrix": {
            "allocated_budget": round(allocated_budget, 2),
            "benchmark_schedule_cost": round(total_benchmark, 2),
            "contractor_quoted_cost": round(total_quoted, 2),
            "budget_variance_pct": round(budget_var_pct, 1),
            "schedule_variance_pct": round(sched_var_pct, 1),
        },
        "items": evaluated
    }


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            phone TEXT,
            password_hash TEXT NOT NULL,
            nid_number TEXT NOT NULL,
            dob TEXT NOT NULL,
            role TEXT DEFAULT 'Citizen',
            is_verified INTEGER DEFAULT 1,
            created_at TEXT
        );
    """)
    cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone TEXT;")
    cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS created_at TEXT;")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS complaints (
            id SERIAL PRIMARY KEY,
            tracking_id TEXT UNIQUE NOT NULL,
            citizen_nid TEXT,
            external_ref TEXT DEFAULT 'অপেক্ষমাণ (Pending)',
            domain TEXT,
            department TEXT,
            district TEXT DEFAULT 'ঢাকা',
            area TEXT DEFAULT '',
            description TEXT,
            draft_text TEXT,
            status TEXT DEFAULT 'Draft',
            status_history TEXT DEFAULT '[]',
            evidence_note TEXT,
            created_at TEXT
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS hazards (
            id SERIAL PRIMARY KEY,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            lat DOUBLE PRECISION NOT NULL,
            lng DOUBLE PRECISION NOT NULL,
            upvotes INTEGER DEFAULT 1,
            status TEXT DEFAULT 'Open',
            created_at TEXT
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS govt_services (
            id SERIAL PRIMARY KEY,
            service_name TEXT NOT NULL,
            ministry TEXT NOT NULL,
            portal_url TEXT NOT NULL,
            required_docs TEXT NOT NULL,
            fee_and_time TEXT NOT NULL
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id SERIAL PRIMARY KEY,
            actor TEXT,
            action TEXT,
            target_id TEXT,
            created_at TEXT
        );
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS boq_projects (
            id SERIAL PRIMARY KEY,
            project_name TEXT NOT NULL,
            agency TEXT NOT NULL,
            allocated_budget DOUBLE PRECISION NOT NULL,
            items_json TEXT NOT NULL,
            updated_by TEXT DEFAULT 'System',
            updated_at TEXT
        );
    """)

    cur.execute("""
        INSERT INTO users (full_name, email, phone, password_hash, nid_number, dob, role, is_verified, created_at)
        VALUES 
        ('তনয় বিশ্বাস বন্ধন', 'tanay@gmail.com', '01711000000', 'citizen123', '2000269874512', '2000-04-22', 'Citizen', 1, '2026-01-02'),
        ('সিস্টেম অ্যাডমিনিস্ট্রেটর', 'admin@civicsphere.gov.bd', '01811000000', 'admin123', '1995547891234', '1995-05-12', 'Admin', 1, '2026-01-01')
        ON CONFLICT (email) DO NOTHING;
    """)

    cur.execute("SELECT COUNT(*) AS cnt FROM boq_projects;")
    if cur.fetchone()["cnt"] == 0:
        default_items = [
            {"item_code": "bituminous_carpeting_sqm", "quantity": 1500, "quoted_unit_rate": 1250},
            {"item_code": "brick_flat_soling_sqm", "quantity": 800, "quoted_unit_rate": 700}
        ]
        cur.execute(
            "INSERT INTO boq_projects (project_name, agency, allocated_budget, items_json, updated_by, updated_at) VALUES (%s, %s, %s, %s, %s, %s)",
            ("উপজেলা সংযোগ সড়ক মেরামত প্রকল্প", "LGED", 2500000.0, json.dumps(default_items, ensure_ascii=False), "System", datetime.now().strftime("%Y-%m-%d %H:%M"))
        )

    cur.execute("SELECT COUNT(*) AS cnt FROM govt_services;")
    if cur.fetchone()["cnt"] == 0:
        services = [
            ("ই-পাসপোর্ট আবেদন ও নবায়ন (e-Passport)", "ইমিগ্রেশন ও পাসপোর্ট অধিদপ্তর", "https://www.epassport.gov.bd", "জাতীয় পরিচয়পত্র (NID) বা জন্ম নিবন্ধন সনদ, অনলাইন আবেদন কপি, ব্যাংক চালান", "৪,০২৫ – ১৩,৮০০ টাকা | ৭–২১ কর্মদিবস"),
            ("জন্ম ও মৃত্যু নিবন্ধন (BDRIS)", "রেজিস্ট্রার জেনারেলের কার্যালয়", "https://bdris.gov.bd", "হাসপাতালের ছাড়পত্র / টিকা কার্ড, পিতা-মাতার এনআইডি ও জন্ম নিবন্ধন", "৫০–১০০ টাকা | ৫–১৫ কর্মদিবস"),
            ("নামজারি ও ভূমি সেবা (e-Mutation)", "ভূমি মন্ত্রণালয়", "https://land.gov.bd", "দলিলের কপি, খতিয়ান, খাজনা পরিশোধের রশিদ, এনআইডি ও ছবি", "১,১৭০ টাকা | ২৮ কর্মদিবস"),
            ("জাতীয় পরিচয়পত্র সেবা (NID Services)", "বাংলাদেশ নির্বাচন কমিশন", "https://services.nidw.gov.bd", "এসএসসি সনদ বা জন্ম নিবন্ধন সনদ, নাগরিকত্ব সনদ", "বিনামূল্যে – ৩৪৫ টাকা | ৭–৩০ কর্মদিবস"),
            ("জাতীয় ভোক্তা অধিকার অভিযোগ (১৬১২১)", "জাতীয় ভোক্তা অধিকার সংরক্ষণ অধিদপ্তর", "https://dncrp.gov.bd", "ক্রয় রশিদ বা ভাউচার, পণ্যের ছবি ও লিখিত বিবরণ", "বিনামূল্যে | আদায়কৃত জরিমানার ২৫% পুরস্কার"),
            ("জাতীয় জরুরি সেবা ও অভিযোগ প্রতিকার (GRS)", "মন্ত্রিপরিষদ বিভাগ / বাংলাদেশ পুলিশ", "https://www.grs.gov.bd", "ঘটনার বিবরণ, তারিখ, স্থান ও প্রমাণপত্র", "বিনামূল্যে | জরুরি সেবা ৯৯৯")
        ]
        cur.executemany(
            "INSERT INTO govt_services (service_name, ministry, portal_url, required_docs, fee_and_time) VALUES (%s, %s, %s, %s, %s)",
            services
        )

    cur.execute("SELECT COUNT(*) AS cnt FROM hazards;")
    if cur.fetchone()["cnt"] == 0:
        hazards = [
            ("মিরপুর ১০ গোলচত্বর সংলগ্ন ভাঙা সড়ক", "ক্ষতিগ্রস্ত রাস্তা", 23.8069, 90.3687, 14, "Open", "2026-04-01"),
            ("ধানমন্ডি ২৭ ড্রেনেজ জলাবদ্ধতা", "জলাবদ্ধতা", 23.7561, 90.3752, 9, "In Progress", "2026-04-02"),
            ("উত্তরা সেক্টর ৭ বর্জ্য স্তূপ", "বর্জ্য ব্যবস্থাপনা", 23.8691, 90.3984, 21, "Resolved", "2026-04-03")
        ]
        cur.executemany(
            "INSERT INTO hazards (title, category, lat, lng, upvotes, status, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            hazards
        )

    cur.execute("SELECT COUNT(*) AS cnt FROM complaints;")
    if cur.fetchone()["cnt"] == 0:
        h1 = json.dumps([
            {"stage": "Draft", "time": "2026-04-01 10:15", "note": "অভিযোগের খসড়া তৈরি করা হয়েছে"},
            {"stage": "Submitted", "time": "2026-04-01 11:30", "note": "অভিযোগটি পর্যালোচনার জন্য সংরক্ষিত হয়েছে"}
        ], ensure_ascii=False)
        cur.execute("""
            INSERT INTO complaints (tracking_id, citizen_nid, external_ref, domain, department, district, area, description, draft_text, status, status_history, evidence_note, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            "NB-2026-4821", "****-****-4512", "অপেক্ষমাণ (Pending)",
            "ক্ষতিগ্রস্ত রাস্তা ও অবকাঠামো", "ঢাকা উত্তর সিটি কর্পোরেশন (DNCC)",
            "ঢাকা", "মিরপুর ১০",
            "মিরপুর ১০ গোলচত্বর সংলগ্ন প্রধান সড়কে বড় গর্ত ও খোলা ম্যানহোল",
            "বরাবর,\nপ্রধান প্রকৌশলী,\nঢাকা উত্তর সিটি কর্পোরেশন (DNCC)\n\nবিষয়: ক্ষতিগ্রস্ত রাস্তা ও খোলা ম্যানহোল সংস্কার সংক্রান্ত আবেদন।\n\nজনাব,\nবিনীত নিবেদন এই যে, মিরপুর ১০ এলাকায় প্রধান সড়কে বড় গর্ত তৈরি হওয়ায় জনসাধারণের চলাচলে চরম দুর্ভোগ সৃষ্টি হচ্ছে। দ্রুত সংস্কারের অনুরোধ জানাচ্ছি।",
            "Submitted", h1, "road_damage_mirpur.jpg", "2026-04-01"
        ))

    conn.commit()
    cur.close()
    conn.close()


@app.on_event("startup")
def on_startup():
    init_db()


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


@app.get("/", response_class=HTMLResponse)
def serve_home():
    candidates = [
        os.path.join(BASE_DIR, "static", "index.html"),
        os.path.join(BASE_DIR, "index.html"),
        os.path.join(BASE_DIR, "static", "index_2.html"),
        os.path.join(BASE_DIR, "index_2.html"),
    ]
    for fpath in candidates:
        if os.path.exists(fpath):
            with open(fpath, "r", encoding="utf-8") as f:
                return HTMLResponse(f.read())
    return HTMLResponse("<h1>index.html ফাইলটি খুঁজে পাওয়া যায়নি!</h1>", status_code=404)


class LoginReq(BaseModel):
    email: str = ""
    identifier: str = ""
    password: str


@app.post("/api/auth/login")
def login(req: LoginReq):
    ident = (req.identifier or req.email or "").strip()
    if not ident or not req.password:
        raise HTTPException(status_code=400, detail="ইমেইল বা মোবাইল নম্বর এবং পাসওয়ার্ড দিন।")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT id, full_name, email, phone, nid_number, dob, role, is_verified, created_at
        FROM users
        WHERE (LOWER(email) = LOWER(%s) OR phone = %s) AND password_hash = %s
    """, (ident, ident, req.password))
    user = cur.fetchone()
    cur.close()
    conn.close()

    if not user:
        raise HTTPException(status_code=401, detail="ভুল ইমেইল/মোবাইল নম্বর অথবা পাসওয়ার্ড।")

    nid = user["nid_number"] or ""
    masked = f"****-****-{nid[-4:]}" if len(nid) >= 4 else "****"
    log_audit(user["role"], f"সফল লগইন: {user['email']}", user["email"])
    return {
        "success": True,
        "user": {
            "id": user["id"],
            "full_name": user["full_name"],
            "email": user["email"],
            "phone": user.get("phone") or "",
            "role": user["role"],
            "nid_number": nid,
            "nid_masked": masked,
            "dob": user.get("dob") or "",
            "created_at": user.get("created_at") or "",
            "is_verified": bool(user["is_verified"])
        }
    }


class RegisterReq(BaseModel):
    full_name: str
    email: str
    phone: str = ""
    password: str
    nid_number: str
    dob: str


@app.post("/api/auth/register")
def register(req: RegisterReq):
    if len(req.nid_number.strip()) < 10:
        raise HTTPException(status_code=400, detail="সঠিক ১০, ১৩ বা ১৭ ডিজিটের NID নম্বর দিন।")
    if len(req.password.strip()) < 6:
        raise HTTPException(status_code=400, detail="পাসওয়ার্ড কমপক্ষে ৬ অক্ষরের হতে হবে।")

    phone_clean = req.phone.strip()
    if phone_clean and (not phone_clean.isdigit() or len(phone_clean) != 11):
        raise HTTPException(status_code=400, detail="সঠিক ১১ ডিজিটের মোবাইল নম্বর দিন।")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id FROM users WHERE LOWER(email) = LOWER(%s)", (req.email.strip(),))
    if cur.fetchone():
        cur.close()
        conn.close()
        raise HTTPException(status_code=400, detail="এই ইমেইল ঠিকানাটি ইতিমধ্যে নিবন্ধিত আছে।")

    if phone_clean:
        cur.execute("SELECT id FROM users WHERE phone = %s", (phone_clean,))
        if cur.fetchone():
            cur.close()
            conn.close()
            raise HTTPException(status_code=400, detail="এই মোবাইল নম্বরটি ইতিমধ্যে নিবন্ধিত আছে।")

    created_today = datetime.now().strftime("%Y-%m-%d")
    cur.execute(
        "INSERT INTO users (full_name, email, phone, password_hash, nid_number, dob, role, is_verified, created_at) VALUES (%s, %s, %s, %s, %s, %s, 'Citizen', 1, %s) RETURNING id",
        (req.full_name.strip(), req.email.strip(), phone_clean, req.password, req.nid_number.strip(), req.dob, created_today)
    )
    new_id = cur.fetchone()["id"]
    conn.commit()
    cur.close()
    conn.close()

    nid = req.nid_number.strip()
    masked = f"****-****-{nid[-4:]}"
    log_audit("Citizen", f"নতুন নাগরিক নিবন্ধন: {req.email}", req.email)
    return {
        "success": True,
        "user": {
            "id": new_id,
            "full_name": req.full_name.strip(),
            "email": req.email.strip(),
            "phone": phone_clean,
            "role": "Citizen",
            "nid_number": nid,
            "nid_masked": masked,
            "dob": req.dob,
            "created_at": created_today,
            "is_verified": True
        }
    }


class ProfileGetReq(BaseModel):
    email: str


@app.post("/api/auth/profile")
def get_user_profile(req: ProfileGetReq):
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, full_name, email, phone, nid_number, dob, role, is_verified, created_at FROM users WHERE LOWER(email) = LOWER(%s)",
        (req.email.strip(),)
    )
    u = cur.fetchone()
    cur.close()
    conn.close()
    if not u:
        raise HTTPException(status_code=404, detail="ব্যবহারকারী খুঁজে পাওয়া যায়নি।")
    nid = u["nid_number"] or ""
    return {
        "success": True,
        "profile": {
            "id": u["id"],
            "full_name": u["full_name"],
            "email": u["email"],
            "phone": u.get("phone") or "",
            "nid_number": nid,
            "nid_masked": f"****-****-{nid[-4:]}" if len(nid) >= 4 else "****",
            "dob": u.get("dob") or "",
            "role": u["role"],
            "created_at": u.get("created_at") or "",
            "is_verified": bool(u["is_verified"])
        }
    }


class ProfileUpdateReq(BaseModel):
    email: str
    full_name: str
    phone: str = ""
    nid_number: str = ""
    dob: str = ""
    current_password: str
    new_password: str = ""


@app.post("/api/auth/update-profile")
def update_user_profile(req: ProfileUpdateReq):
    if not req.current_password:
        raise HTTPException(status_code=400, detail="তথ্য পরিবর্তন করতে বর্তমান পাসওয়ার্ড প্রদান করা আবশ্যক।")
    if not req.full_name.strip():
        raise HTTPException(status_code=400, detail="পূর্ণ নাম খালি রাখা যাবে না।")

    phone_clean = req.phone.strip()
    if phone_clean and (not phone_clean.isdigit() or len(phone_clean) != 11):
        raise HTTPException(status_code=400, detail="সঠিক ১১ ডিজিটের মোবাইল নম্বর দিন।")

    nid_clean = req.nid_number.strip()
    if nid_clean and len(nid_clean) < 10:
        raise HTTPException(status_code=400, detail="সঠিক ১০, ১৩ বা ১৭ ডিজিটের NID নম্বর দিন।")

    if req.new_password.strip() and len(req.new_password.strip()) < 6:
        raise HTTPException(status_code=400, detail="নতুন পাসওয়ার্ড কমপক্ষে ৬ অক্ষরের হতে হবে।")

    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, full_name, email, phone, password_hash, nid_number, dob, role, is_verified, created_at FROM users WHERE LOWER(email) = LOWER(%s)",
        (req.email.strip(),)
    )
    user = cur.fetchone()
    if not user:
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="ব্যবহারকারীর অ্যাকাউন্ট পাওয়া যায়নি।")

    if user["password_hash"] != req.current_password:
        cur.close()
        conn.close()
        raise HTTPException(status_code=401, detail="বর্তমান পাসওয়ার্ডটি সঠিক নয়! তথ্য আপডেট বাতিল করা হয়েছে।")

    if phone_clean:
        cur.execute("SELECT id FROM users WHERE phone = %s AND id != %s", (phone_clean, user["id"]))
        if cur.fetchone():
            cur.close()
            conn.close()
            raise HTTPException(status_code=400, detail="এই মোবাইল নম্বরটি অন্য অ্যাকাউন্টে ব্যবহৃত হচ্ছে।")

    final_password = req.new_password.strip() if req.new_password.strip() else user["password_hash"]
    final_nid = nid_clean if nid_clean else user["nid_number"]
    final_dob = req.dob.strip() if req.dob.strip() else user["dob"]

    cur.execute("""
        UPDATE users
        SET full_name = %s, phone = %s, nid_number = %s, dob = %s, password_hash = %s
        WHERE id = %s
    """, (req.full_name.strip(), phone_clean, final_nid, final_dob, final_password, user["id"]))
    conn.commit()
    cur.close()
    conn.close()

    masked = f"****-****-{final_nid[-4:]}" if len(final_nid) >= 4 else "****"
    log_audit(user["role"], f"প্রোফাইল তথ্য হালনাগাদ: {user['email']}", user["email"])
    return {
        "success": True,
        "user": {
            "id": user["id"],
            "full_name": req.full_name.strip(),
            "email": user["email"],
            "phone": phone_clean,
            "role": user["role"],
            "nid_number": final_nid,
            "nid_masked": masked,
            "dob": final_dob,
            "created_at": user.get("created_at") or "",
            "is_verified": bool(user["is_verified"])
        }
    }


class ChatReq(BaseModel):
    message: str


@app.post("/api/ai/chat")
def civic_ai_chat(req: ChatReq):
    msg = req.message.strip()
    m = msg.lower()

    if any(k in m for k in ["জন্ম", "birth", "nibondhon", "bdris"]):
        fallback_ans = (
            "জন্ম নিবন্ধন নতুন আবেদন বা সংশোধনের জন্য অনলাইনে bdris.gov.bd পোর্টালে আবেদন করতে হয়। "
            "প্রয়োজনীয় কাগজপত্র: পিতা-মাতার এনআইডি (NID) ও জন্ম নিবন্ধন সনদ, হাসপাতালের ছাড়পত্র বা টিকা কার্ড। "
            "আবেদন প্রিন্ট করে সংশ্লিষ্ট ইউনিয়ন পরিষদ বা সিটি কর্পোরেশন কার্যালয়ে জমা দিন।"
        )
        link_title, link_url = "জন্ম ও মৃত্যু নিবন্ধন পোর্টাল (BDRIS)", "https://bdris.gov.bd"
    elif any(k in m for k in ["পাসপোর্ট", "passport"]):
        fallback_ans = (
            "ই-পাসপোর্টের জন্য epassport.gov.bd পোর্টালে অনলাইনে ফর্ম পূরণ করে ব্যাংক চালানের মাধ্যমে ফি জমা দিন। "
            "নির্ধারিত তারিখে এনআইডি (NID) ও আবেদন কপিসহ আঞ্চলিক পাসপোর্ট অফিসে বায়োমেট্রিক প্রদান করুন।"
        )
        link_title, link_url = "ই-পাসপোর্ট পোর্টাল (e-Passport)", "https://www.epassport.gov.bd"
    elif any(k in m for k in ["ভোক্তা", "দাম", "mrp", "consumer", "১৬১২১"]):
        fallback_ans = (
            "পণ্যের নির্ধারিত খুচরা মূল্যের (MRP) চেয়ে বেশি দাম নিলে বা ভেজাল পণ্য বিক্রি করলে ক্রয় রশিদসহ "
            "জাতীয় ভোক্তা অধিকার সংরক্ষণ অধিদপ্তরের হেল্পলাইন ১৬১২১ নম্বরে অভিযোগ করুন। অভিযোগ প্রমাণিত হলে জরিমানার ২৫% পুরস্কার পাবেন।"
        )
        link_title, link_url = "জাতীয় ভোক্তা অধিকার সংরক্ষণ অধিদপ্তর", "https://dncrp.gov.bd"
    elif any(k in m for k in ["রাস্তা", "ড্রেন", "বর্জ্য", "road", "drain", "অভিযোগ"]):
        fallback_ans = (
            "এলাকার ভাঙা রাস্তা, জলাবদ্ধতা বা বর্জ্য সমস্যার জন্য 'এআই সহায়ক ও অভিযোগ তৈরি' ট্যাবে গিয়ে জেলা ও এলাকার নাম দিয়ে অভিযোগপত্র তৈরি করুন। "
            "এছাড়া কেন্দ্রীয় অভিযোগ প্রতিকার ব্যবস্থা (GRS) পোর্টালেও অনলাইনে অভিযোগ জমা দেওয়া যায়।"
        )
        link_title, link_url = "কেন্দ্রীয় অভিযোগ প্রতিকার ব্যবস্থা (GRS)", "https://www.grs.gov.bd"
    else:
        fallback_ans = (
            "সরকারি যেকোনো সেবার জন্য সাধারণত জাতীয় পরিচয়পত্র (NID), সদ্য তোলা পাসপোর্ট সাইজের ছবি, "
            "নাগরিকত্ব সনদ এবং প্রযোজ্য ক্ষেত্রে ব্যাংক চালানের কপি প্রয়োজন হয়। নির্দিষ্ট সেবার তথ্য জানতে 'সরকারি সেবা নির্দেশিকা' দেখুন অথবা ৩৩৩ নম্বরে কল করুন।"
        )
        link_title, link_url = "বাংলাদেশ জাতীয় তথ্য বাতায়ন", "https://bangladesh.gov.bd"

    ai_reply = call_ai_text(
        f"নাগরিকের প্রশ্ন: {msg}\n\nবাংলাদেশের সরকারি সেবা ও নাগরিক অধিকারের আলোকে সংক্ষিপ্ত, নির্ভুল ও সহজ বাংলায় উত্তর দিন।",
        system_instruction="আপনি নাগরিক বন্ধু (NagorikBondhu)-এর বাংলা এআই সহায়ক। বাংলাদেশের সরকারি সেবা, আইন ও নাগরিক প্রক্রিয়া সম্পর্কে সহজ, ভদ্র ও নির্ভুল বাংলায় তথ্য দিন।"
    )

    return {
        "source_type": "AI-চালিত নির্দেশিকা (AI Guidance)",
        "answer": ai_reply if ai_reply else fallback_ans,
        "verified_link_title": link_title,
        "verified_link_url": link_url
    }


class AnalyzeReq(BaseModel):
    prompt: str
    district: str = "ঢাকা"
    area: str = ""
    category: str = ""


@app.post("/api/ai/analyze")
def analyze_issue(req: AnalyzeReq):
    p = (req.prompt + " " + req.category).lower()
    if any(k in p for k in ["consumer", "ভোক্তা", "mrp", "দাম", "অতিরিক্ত"]):
        domain, dept, law = "ভোক্তা অধিকার ও বাজার তদারকি", "জাতীয় ভোক্তা অধিকার সংরক্ষণ অধিদপ্তর (DNCRP)", "ভোক্তা অধিকার সংরক্ষণ আইন, ২০০৯"
    elif any(k in p for k in ["bribe", "ঘুষ", "দুর্নীতি", "corruption"]):
        domain, dept, law = "দুর্নীতি ও অনিয়ম প্রতিরোধ", "দুর্নীতি দমন কমিশন (দুদক) / GRS সেল", "দুর্নীতি দমন কমিশন আইন, ২০০৪"
    elif any(k in p for k in ["water", "জলাবদ্ধতা", "ড্রেন", "drain"]):
        domain, dept, law = "জলাবদ্ধতা ও পয়ঃনিষ্কাশন", "ওয়াসা (WASA) / সিটি কর্পোরেশন", "স্থানীয় সরকার (সিটি কর্পোরেশন) আইন, ২০০৯"
    elif any(k in p for k in ["waste", "বর্জ্য", "ময়লা", "garbage"]):
        domain, dept, law = "বর্জ্য ব্যবস্থাপনা ও পরিচ্ছন্নতা", "সিটি কর্পোরেশন / পৌরসভা বর্জ্য ব্যবস্থাপনা বিভাগ", "স্থানীয় সরকার আইন, ২০০৯"
    elif any(k in p for k in ["light", "বাতি", "streetlight"]):
        domain, dept, law = "সড়কবাতি ও বিদ্যুৎ", "সিটি কর্পোরেশন বিদ্যুৎ বিভাগ / ডিপিডিসি", "বিদ্যুৎ আইন, ২০১৮"
    else:
        domain, dept, law = "ক্ষতিগ্রস্ত রাস্তা ও অবকাঠামো", "সিটি কর্পোরেশন / এলজিইডি (LGED)", "স্থানীয় সরকার প্রকৌশল বিধিমালা"

    loc_text = f"জেলা: {req.district}, এলাকা: {req.area}" if req.area else f"জেলা: {req.district}"

    ai_draft = call_ai_text(
        f"জেলা: {req.district}\nএলাকা: {req.area or 'নির্ধারিত নয়'}\nক্যাটাগরি: {req.category or domain}\nকর্তৃপক্ষ: {dept}\nপ্রযোজ্য আইন: {law}\nসমস্যার বিবরণ: {req.prompt}\n\nউপরের তথ্যের ভিত্তিতে একটি পরিশীলিত ও আনুষ্ঠানিক বাংলা নাগরিক অভিযোগপত্র তৈরি করুন।",
        system_instruction="আপনি বাংলাদেশের নাগরিক অভিযোগপত্র খসড়া তৈরির সহায়ক। নির্ভুল ও প্রাঞ্জল বাংলায় আনুষ্ঠানিক আবেদনপত্র লিখুন।"
    )

    draft = ai_draft if ai_draft else (
        f"বরাবর,\n"
        f"দায়িত্বপ্রাপ্ত কর্মকর্তা,\n"
        f"{dept}\n"
        f"{loc_text}\n\n"
        f"বিষয়: {domain} সংক্রান্ত আনুষ্ঠানিক নাগরিক অভিযোগ।\n\n"
        f"জনাব,\n"
        f"বিনীত নিবেদন এই যে, আমি {loc_text} এলাকার একজন সচেতন নাগরিক। আমাদের এলাকায় নিচের সমস্যাটি জনদুর্ভোগ সৃষ্টি করছে:\n"
        f"\" {req.prompt} \"\n\n"
        f"প্রযোজ্য আইন/বিধি ({law}) অনুযায়ী বিষয়টি দ্রুত তদন্তপূর্বক প্রয়োজনীয় ব্যবস্থা গ্রহণের জন্য বিনীত অনুরোধ জানাচ্ছি।\n\n"
        f"বিনীত নিবেদক,\n"
        f"একজন ভুক্তভোগী নাগরিক"
    )
    return {"domain": domain, "department": dept, "law": law, "draft": draft}


class ComplaintReq(BaseModel):
    citizen_nid: str
    domain: str
    department: str
    district: str = "ঢাকা"
    area: str = ""
    description: str
    draft_text: str
    evidence_note: str = "কোনো ফাইল সংযুক্ত নেই"


@app.post("/api/complaints")
def create_complaint(req: ComplaintReq):
    tracking_id = f"NB-2026-{random.randint(1200, 9999)}"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    init_history = json.dumps([{"stage": "Draft", "time": now_str, "note": "অভিযোগের খসড়া তৈরি ও সংরক্ষণ করা হয়েছে"}], ensure_ascii=False)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO complaints (tracking_id, citizen_nid, external_ref, domain, department, district, area, description, draft_text, status, status_history, evidence_note, created_at) 
        VALUES (%s, %s, 'অপেক্ষমাণ (Pending)', %s, %s, %s, %s, %s, %s, 'Draft', %s, %s, %s)
    """, (tracking_id, req.citizen_nid, req.domain, req.department, req.district, req.area, req.description, req.draft_text, init_history, req.evidence_note, datetime.now().strftime("%Y-%m-%d")))
    conn.commit()
    cur.close()
    conn.close()
    log_audit("Citizen", f"অভিযোগ সংরক্ষণ ({req.domain})", tracking_id)
    return {"tracking_id": tracking_id}


@app.get("/api/complaints")
def get_complaints():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM complaints ORDER BY id DESC")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


class StatusUpdateReq(BaseModel):
    status: str
    external_ref: str = None


@app.patch("/api/complaints/{tracking_id}/status")
def update_complaint_status(tracking_id: str, req: StatusUpdateReq):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status_history, external_ref FROM complaints WHERE tracking_id = %s", (tracking_id,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="অভিযোগ খুঁজে পাওয়া যায়নি")

    try:
        history = json.loads(row["status_history"] or "[]")
    except Exception:
        history = []

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    history.append({"stage": req.status, "time": now_str, "note": f"অবস্থা '{req.status}'-এ পরিবর্তন করা হয়েছে"})
    new_ref = req.external_ref if req.external_ref else row["external_ref"]

    cur.execute(
        "UPDATE complaints SET status = %s, external_ref = %s, status_history = %s WHERE tracking_id = %s",
        (req.status, new_ref, json.dumps(history, ensure_ascii=False), tracking_id)
    )
    conn.commit()
    cur.close()
    conn.close()
    log_audit("User/Admin", f"অভিযোগের স্ট্যাটাস আপডেট -> {req.status}", tracking_id)
    return {"success": True}


@app.get("/api/boq/rates")
def get_boq_rates():
    return SCHEDULE_RATES


@app.get("/api/boq/current")
def get_current_boq():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM boq_projects ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    cur.close()
    conn.close()

    if not row:
        default_items = [
            {"item_code": "bituminous_carpeting_sqm", "quantity": 1500, "quoted_unit_rate": 1250},
            {"item_code": "brick_flat_soling_sqm", "quantity": 800, "quoted_unit_rate": 700}
        ]
        return compute_boq_audit_data("উপজেলা সংযোগ সড়ক মেরামত প্রকল্প", "LGED", 2500000.0, default_items, "System", "")

    try:
        raw_items = json.loads(row.get("items_json") or "[]")
    except Exception:
        raw_items = []

    return compute_boq_audit_data(
        row["project_name"],
        row["agency"],
        float(row["allocated_budget"] or 0),
        raw_items,
        row.get("updated_by") or "Admin",
        row.get("updated_at") or ""
    )


class BoqItem(BaseModel):
    item_code: str
    quantity: float
    quoted_unit_rate: float


class BoqAuditReq(BaseModel):
    admin_email: str = ""
    project_name: str
    agency: str = "LGED"
    allocated_budget: float
    items: list[BoqItem]


@app.post("/api/boq/audit")
def audit_boq(req: BoqAuditReq):
    admin_email = (req.admin_email or "").strip().lower()
    if not admin_email:
        raise HTTPException(status_code=403, detail="শুধুমাত্র অ্যাডমিন প্রকল্প ব্যয় তথ্য সম্পাদনা ও অডিট করতে পারবেন।")

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT role, email FROM users WHERE LOWER(email) = %s", (admin_email,))
    u = cur.fetchone()
    if not u or u.get("role") != "Admin":
        cur.close()
        conn.close()
        raise HTTPException(status_code=403, detail="অনুমতি নেই: শুধুমাত্র অ্যাডমিন অ্যাকাউন্ট থেকে প্রকল্প ব্যয় পরিবর্তন করা যাবে।")

    raw_items = [it.model_dump() for it in req.items]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    cur.execute(
        "INSERT INTO boq_projects (project_name, agency, allocated_budget, items_json, updated_by, updated_at) VALUES (%s, %s, %s, %s, %s, %s)",
        (req.project_name.strip(), req.agency.upper(), float(req.allocated_budget), json.dumps(raw_items, ensure_ascii=False), u["email"], now_str)
    )
    conn.commit()
    cur.close()
    conn.close()

    log_audit("Admin", f"প্রকল্প ব্যয় (BOQ) তথ্য হালনাগাদ ও অডিট ({req.project_name})", "BOQ-AUDIT")
    return compute_boq_audit_data(req.project_name.strip(), req.agency, float(req.allocated_budget), raw_items, u["email"], now_str)


class BoqAskReq(BaseModel):
    question: str


@app.post("/api/boq/ask")
def ask_boq_ai(req: BoqAskReq):
    q = (req.question or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="প্রশ্ন খালি রাখা যাবে না।")

    current_audit = get_current_boq()
    rates_summary = "\n".join(
        [f"- {v['name']}: LGED ৳{v['lged']}, PWD ৳{v['pwd']} ({v['unit']})" for v in SCHEDULE_RATES.values()]
    )
    audit_json = json.dumps(current_audit, ensure_ascii=False)

    ai_ans = call_ai_text(
        f"সরকারি শিডিউল রেট তালিকা:\n{rates_summary}\n\nডাটাবেজে সংরক্ষিত বর্তমান সরকারি প্রকল্পের রিয়েল অডিট তথ্য:\n{audit_json}\n\nনাগরিকের প্রশ্ন: {q}\n\nউপরের রিয়েল প্রকল্পের ডাটা ও সরকারি শিডিউল রেটের আলোকে সহজ বাংলায় নির্ভুল, তথ্যবহুল ও স্পষ্ট উত্তর দিন। কোনো কাল্পনিক সংখ্যা বানাবেন না; সরাসরি উপরের ডাটা থেকে হিসাব ও তথ্য দিন।",
        system_instruction="আপনি নাগরিক বন্ধু (NagorikBondhu)-এর সরকারি প্রকল্প ব্যয় ও BOQ স্বচ্ছতা AI বিশ্লেষক। ডাটাবেজের রিয়েল তথ্যের ভিত্তিতে নাগরিককে সহায়তা করুন।"
    )

    if ai_ans:
        return {"source_type": "BOQ AI বিশ্লেষক (Live Data)", "answer": ai_ans}

    m = current_audit["matrix"]
    items_txt = "\n".join([
        f"• {i['name']}: পরিমাণ {i['quantity']} {i['unit']}, সরকারি দর ৳{i['standard_rate']}, প্রস্তাবিত দর ৳{i['quoted_rate']} ({i['rate_variance_pct']}%, {i['flag']})"
        for i in current_audit["items"]
    ])
    fallback_ans = (
        f"প্রকল্প: {current_audit['project_name']} ({current_audit['agency']} শিডিউল)\n"
        f"বরাদ্দকৃত বাজেট: ৳{m['allocated_budget']:,.0f} | সরকারি শিডিউল মূল্য: ৳{m['benchmark_schedule_cost']:,.0f} | প্রস্তাবিত মূল্য: ৳{m['contractor_quoted_cost']:,.0f}\n"
        f"বাজেট পার্থক্য: {m['budget_variance_pct']}% | শিডিউল পার্থক্য: {m['schedule_variance_pct']}%\n\n"
        f"আইটেমভিত্তিক হিসাব:\n{items_txt}"
    )
    return {"source_type": "BOQ রিয়েল ডাটা রিপোর্ট", "answer": fallback_ans}


class HazardReq(BaseModel):
    title: str
    category: str
    lat: float
    lng: float
    force_create: bool = False


@app.post("/api/hazards")
def post_hazard(req: HazardReq):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM hazards")
    existing = cur.fetchall()

    if not req.force_create:
        for h in existing:
            dist = haversine_meters(req.lat, req.lng, h["lat"], h["lng"])
            if dist <= 100.0:
                cur.close()
                conn.close()
                return {
                    "duplicate_detected": True,
                    "distance_meters": round(dist, 1),
                    "existing_hazard": dict(h)
                }

    cur.execute(
        "INSERT INTO hazards (title, category, lat, lng, upvotes, status, created_at) VALUES (%s, %s, %s, %s, %s, 'Open', %s)",
        (req.title, req.category, req.lat, req.lng, 1, datetime.now().strftime("%Y-%m-%d"))
    )
    conn.commit()
    cur.close()
    conn.close()
    log_audit("Citizen", f"ম্যাপে সমস্যা পিন: {req.title}", "HAZ-NEW")
    return {"duplicate_detected": False}


@app.post("/api/hazards/{hazard_id}/upvote")
def upvote_hazard(hazard_id: int):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE hazards SET upvotes = upvotes + 1 WHERE id = %s", (hazard_id,))
    conn.commit()
    cur.close()
    conn.close()
    return {"success": True}


@app.get("/api/hazards")
def get_hazards():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM hazards ORDER BY upvotes DESC")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@app.get("/api/services")
def get_services():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM govt_services ORDER BY id ASC")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@app.get("/api/admin/analytics")
def admin_analytics():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone TEXT")
    cur.execute("SELECT domain, status, district FROM complaints")
    complaints = cur.fetchall()
    cur.execute("SELECT category, upvotes, status FROM hazards")
    hazards = cur.fetchall()
    cur.execute("SELECT id, full_name, email, phone, nid_number, dob, role, is_verified, created_at FROM users ORDER BY id DESC")
    users = cur.fetchall()
    cur.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 25")
    logs = cur.fetchall()
    cur.close()
    conn.close()

    status_counts = {"Draft": 0, "Submitted": 0, "In Progress": 0, "Resolved": 0}
    domain_counts = {}
    area_counts = {}

    for c in complaints:
        st = c["status"]
        status_counts[st] = status_counts.get(st, 0) + 1
        dom = c["domain"] or "অন্যান্য"
        domain_counts[dom] = domain_counts.get(dom, 0) + 1
        dist = c["district"] or "ঢাকা"
        area_counts[dist] = area_counts.get(dist, 0) + 1

    user_rows = []
    for u in users:
        ud = dict(u)
        nid = ud.get("nid_number") or ""
        ud["phone"] = ud.get("phone") or ""
        ud["nid_number"] = nid
        ud["dob"] = ud.get("dob") or ""
        ud["created_at"] = ud.get("created_at") or ""
        ud["nid_masked"] = f"****-****-{nid[-4:]}" if len(nid) >= 4 else (nid or "****")
        user_rows.append(ud)

    return {
        "total_complaints": len(complaints),
        "pending_complaints": status_counts.get("Draft", 0) + status_counts.get("Submitted", 0),
        "inprogress_complaints": status_counts.get("In Progress", 0),
        "resolved_complaints": status_counts.get("Resolved", 0),
        "total_hazards": len(hazards),
        "total_users": len(users),
        "users": user_rows,
        "status_counts": status_counts,
        "domain_counts": domain_counts,
        "area_counts": area_counts,
        "audit_logs": [dict(l) for l in logs]
    }
