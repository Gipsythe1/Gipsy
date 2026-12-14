import os, sqlite3, hashlib, secrets
from datetime import date, datetime
import streamlit as st
import pandas as pd

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "rentwise.db")

PLANS = {
    "Starter": {"price": 499, "units": 5, "features": "Rent records, tenant register, receipts, email reminders"},
    "Professional": {"price": 999, "units": 30, "features": "Everything in Starter, M-Pesa-ready records, utility billing, chat, analytics"},
    "Enterprise": {"price": 2499, "units": 100, "features": "Everything in Professional, staff accounts, advanced reports, priority support"},
}

def db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'Landlord',
            plan TEXT NOT NULL DEFAULT 'Starter', created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS properties(
            id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, name TEXT NOT NULL,
            address TEXT, units INTEGER DEFAULT 1, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tenants(
            id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, property_id INTEGER,
            name TEXT NOT NULL, email TEXT, phone TEXT, unit TEXT, rent REAL DEFAULT 0,
            due_day INTEGER DEFAULT 1, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS payments(
            id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, tenant_id INTEGER NOT NULL,
            amount REAL NOT NULL, method TEXT NOT NULL, reference TEXT, paid_on TEXT NOT NULL,
            period TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS utility_bills(
            id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, tenant_id INTEGER NOT NULL,
            utility TEXT NOT NULL, previous REAL NOT NULL, current REAL NOT NULL,
            rate REAL NOT NULL, amount REAL NOT NULL, bill_month TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, tenant_id INTEGER,
            sender TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS subscription_payments(
            id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, plan TEXT NOT NULL,
            amount REAL NOT NULL, method TEXT NOT NULL, status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)
init_db()

def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${digest}"

def verify_password(password, stored):
    try:
        salt, digest = stored.split("$", 1)
        return secrets.compare_digest(hash_password(password, salt).split("$", 1)[1], digest)
    except Exception:
        return False

def q(sql, params=(), one=False):
    with db() as c:
        cur = c.execute(sql, params)
        rows = cur.fetchall()
        return (rows[0] if rows else None) if one else rows

def execute(sql, params=()):
    with db() as c:
        cur = c.execute(sql, params)
        c.commit()
        return cur.lastrowid

def money(v):
    return f"KSh {float(v or 0):,.2f}"

def current_user():
    return st.session_state.get("user")

def tenants_for(user_id):
    return q("SELECT * FROM tenants WHERE owner_id=? ORDER BY name", (user_id,))

def login_panel():
    st.markdown("<h1 style='font-size:2.8rem;background:linear-gradient(90deg,#2563EB,#7C3AED,#0D9488);-webkit-background-clip:text;color:transparent;margin-bottom:0'>🏠 RentWise</h1>", unsafe_allow_html=True)
    st.caption("Bright, simple property management")
    tab1, tab2 = st.tabs(["Sign in", "Create landlord account"])
    with tab1:
        with st.form("login"):
            email = st.text_input("Email address").strip().lower()
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", use_container_width=True)
        if submitted:
            user = q("SELECT * FROM users WHERE email=?", (email,), one=True)
            if user and verify_password(password, user["password_hash"]):
                st.session_state.user = dict(user)
                st.rerun()
            else:
                st.error("Email or password is incorrect.")
    with tab2:
        with st.form("register"):
            name = st.text_input("Your name")
            email = st.text_input("Email address", key="reg_email").strip().lower()
            password = st.text_input("Create password", type="password", key="reg_pass")
            confirm = st.text_input("Confirm password", type="password")
            submitted = st.form_submit_button("Create account", use_container_width=True)
        if submitted:
            if not name.strip() or not email or len(password) < 8:
                st.error("Enter your name and email, and use a password of at least 8 characters.")
            elif password != confirm:
                st.error("Passwords do not match.")
            else:
                try:
                    execute("INSERT INTO users(name,email,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                            (name.strip(), email, hash_password(password), "Landlord", datetime.now().isoformat()))
                    st.success("Account created. Sign in using your details.")
                except sqlite3.IntegrityError:
                    st.error("That email already has an account.")

def landlord_home(user):
    uid = user["id"]
    tenants = tenants_for(uid)
    total_rent = sum(float(t["rent"] or 0) for t in tenants)
    this_month = date.today().strftime("%Y-%m")
    paid_rows = q("SELECT COALESCE(SUM(amount),0) AS total FROM payments WHERE owner_id=? AND period=?",
                  (uid, this_month), one=True)
    collected = float(paid_rows["total"] or 0)
    c1,c2,c3,c4 = st.columns(4)
    c1.metric("Tenants", len(tenants))
    c2.metric("Monthly expected", money(total_rent))
    c3.metric("Collected this month", money(collected))
    c4.metric("Outstanding", money(max(total_rent-collected,0)))
    st.subheader("Rent collection")
    if tenants:
        data=[]
        for t in tenants:
            paid=q("SELECT COALESCE(SUM(amount),0) AS total FROM payments WHERE tenant_id=? AND period=?",
                   (t["id"],this_month),one=True)
            data.append({"Tenant":t["name"],"Unit":t["unit"] or "—","Rent":float(t["rent"] or 0),
                         "Paid this month":float(paid["total"] or 0),
                         "Balance":max(float(t["rent"] or 0)-float(paid["total"] or 0),0)})
        st.dataframe(pd.DataFrame(data), use_container_width=True, hide_index=True)
    else:
        st.info("Add a property and tenant to start tracking rent.")

def landlord_pages(user):
    uid=user["id"]
    st.sidebar.markdown("<h2 style='color:white!important'>🏠 RentWise</h2>", unsafe_allow_html=True)
    st.sidebar.caption(f"Signed in as {user['name']}")
    page=st.sidebar.radio("Navigation",["Overview","Properties","Tenants","Record payment","Utility bills","Tenant chat","Subscription","Reports"])
    if st.sidebar.button("Sign out",use_container_width=True):
        st.session_state.clear(); st.rerun()

    if page=="Overview":
        st.title("Landlord dashboard")
        landlord_home(user)
    elif page=="Properties":
        st.title("Properties")
        with st.form("add_property"):
            name=st.text_input("Property name")
            address=st.text_input("Address")
            units=st.number_input("Number of units",min_value=1,value=1,step=1)
            ok=st.form_submit_button("Add property")
        if ok:
            if name.strip():
                execute("INSERT INTO properties(owner_id,name,address,units,created_at) VALUES(?,?,?,?,?)",
                        (uid,name.strip(),address,int(units),datetime.now().isoformat()))
                st.success("Property added."); st.rerun()
            else: st.error("Enter a property name.")
        rows=q("SELECT name,address,units FROM properties WHERE owner_id=? ORDER BY id DESC",(uid,))
        st.dataframe(pd.DataFrame([dict(x) for x in rows]),use_container_width=True,hide_index=True) if rows else st.info("No properties yet.")
    elif page=="Tenants":
        st.title("Tenants")
        props=q("SELECT * FROM properties WHERE owner_id=?",(uid,))
        with st.form("add_tenant"):
            name=st.text_input("Tenant full name")
            email=st.text_input("Tenant email")
            phone=st.text_input("Phone number")
            prop_options={"No property selected":None}
            prop_options.update({f'{p["name"]} (ID {p["id"]})':p["id"] for p in props})
            prop_label=st.selectbox("Property",list(prop_options))
            unit=st.text_input("Unit / house number")
            rent=st.number_input("Monthly rent (KSh)",min_value=0.0,step=500.0)
            due=st.number_input("Rent due day",min_value=1,max_value=28,value=1)
            ok=st.form_submit_button("Add tenant")
        if ok:
            if name.strip():
                execute("""INSERT INTO tenants(owner_id,property_id,name,email,phone,unit,rent,due_day,created_at)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                        (uid,prop_options[prop_label],name.strip(),email.strip(),phone.strip(),unit.strip(),rent,int(due),datetime.now().isoformat()))
                st.success("Tenant added."); st.rerun()
            else: st.error("Tenant name is required.")
        rows=tenants_for(uid)
        if rows:
            st.dataframe(pd.DataFrame([{"Name":t["name"],"Email":t["email"],"Phone":t["phone"],"Unit":t["unit"],"Rent (KSh)":t["rent"]} for t in rows]),use_container_width=True,hide_index=True)
            st.divider()
            st.subheader("Remove tenant")
            chosen=st.selectbox("Select tenant",rows,format_func=lambda t:f'{t["name"]} — {t["unit"] or "No unit"}')
            if st.button("Delete selected tenant"):
                execute("DELETE FROM tenants WHERE id=? AND owner_id=?",(chosen["id"],uid))
                st.warning("Tenant deleted. Existing payment records are retained."); st.rerun()
        else: st.info("No tenants added yet.")
    elif page=="Record payment":
        st.title("Record rent payment")
        ts=tenants_for(uid)
        if not ts: st.info("Add a tenant first.")
        else:
            with st.form("payment"):
                t=st.selectbox("Tenant",ts,format_func=lambda x:f'{x["name"]} ({x["unit"] or "—"})')
                amount=st.number_input("Amount received (KSh)",min_value=1.0,step=500.0)
                method=st.selectbox("Payment method",["M-Pesa (manual confirmation)","Bank transfer","Cash","Other"])
                ref=st.text_input("Transaction reference (optional)")
                period=st.text_input("Rent month (YYYY-MM)",value=date.today().strftime("%Y-%m"))
                paid=date_input=date.today()
                ok=st.form_submit_button("Save payment")
            if ok:
                execute("INSERT INTO payments(owner_id,tenant_id,amount,method,reference,paid_on,period) VALUES(?,?,?,?,?,?,?)",
                        (uid,t["id"],amount,method,ref.strip(),str(paid),period.strip()))
                st.success("Payment record saved."); st.rerun()
    elif page=="Utility bills":
        st.title("Water & electricity billing")
        ts=tenants_for(uid)
        if not ts: st.info("Add tenants first.")
        else:
            with st.form("utility"):
                t=st.selectbox("Tenant",ts,format_func=lambda x:f'{x["name"]} ({x["unit"] or "—"})')
                utility=st.selectbox("Utility",["Water","Electricity"])
                prev=st.number_input("Previous meter reading",min_value=0.0)
                curr=st.number_input("Current meter reading",min_value=0.0)
                rate=st.number_input("Rate per unit (KSh)",min_value=0.0,step=1.0)
                month=st.text_input("Billing month (YYYY-MM)",value=date.today().strftime("%Y-%m"))
                ok=st.form_submit_button("Calculate and save bill")
            if ok:
                if curr<prev: st.error("Current reading cannot be lower than previous reading.")
                else:
                    amount=(curr-prev)*rate
                    execute("""INSERT INTO utility_bills(owner_id,tenant_id,utility,previous,current,rate,amount,bill_month,created_at)
                                VALUES(?,?,?,?,?,?,?,?,?)""",(uid,t["id"],utility,prev,curr,rate,amount,month.strip(),datetime.now().isoformat()))
                    st.success(f"{utility} bill saved: {money(amount)}")
        bills=q("""SELECT b.*,t.name FROM utility_bills b JOIN tenants t ON b.tenant_id=t.id
                   WHERE b.owner_id=? ORDER BY b.id DESC""",(uid,))
        if bills:
            st.dataframe(pd.DataFrame([{"Tenant":b["name"],"Utility":b["utility"],"Month":b["bill_month"],
                "Usage":b["current"]-b["previous"],"Amount":money(b["amount"])} for b in bills]),use_container_width=True,hide_index=True)
    elif page=="Tenant chat":
        st.title("Tenant chat")
        ts=tenants_for(uid)
        if not ts: st.info("Add tenants first.")
        else:
            tenant=st.selectbox("Conversation",ts,format_func=lambda x:x["name"])
            msgs=q("SELECT * FROM messages WHERE owner_id=? AND tenant_id=? ORDER BY id",(uid,tenant["id"]))
            for m in msgs:
                st.chat_message("assistant" if m["sender"]=="Landlord" else "user").write(f'**{m["sender"]}:** {m["body"]}')
            body=st.chat_input("Write a message")
            if body:
                execute("INSERT INTO messages(owner_id,tenant_id,sender,body,created_at) VALUES(?,?,?,?,?)",
                        (uid,tenant["id"],"Landlord",body,datetime.now().isoformat()))
                st.rerun()
            st.caption("Prototype chat is stored locally; it does not send messages to a tenant's device.")
    elif page=="Subscription":
        st.title("Landlord subscription")
        current=user["plan"]
        st.write(f"Current plan: **{current}**")
        cols=st.columns(3)
        for col,(name,p) in zip(cols,PLANS.items()):
            with col:
                st.subheader(name)
                st.metric("Monthly",money(p["price"]))
                st.write(f"Up to {p['units']} units")
                st.caption(p["features"])
                if st.button("Choose "+name,key="plan_"+name,use_container_width=True):
                    st.session_state.pending_plan=name
        if st.session_state.get("pending_plan"):
            plan=st.session_state.pending_plan
            st.info(f"You selected {plan} at {money(PLANS[plan]['price'])}/month.")
            method=st.selectbox("Subscription payment method",["M-Pesa","Card"],key="submethod")
            if st.button("Record demo subscription payment"):
                execute("INSERT INTO subscription_payments(owner_id,plan,amount,method,status,created_at) VALUES(?,?,?,?,?,?)",
                        (uid,plan,PLANS[plan]["price"],method,"DEMO - NOT PAID",datetime.now().isoformat()))
                execute("UPDATE users SET plan=? WHERE id=?",(plan,uid))
                st.session_state.user["plan"]=plan
                st.session_state.pending_plan=None
                st.success("Demo plan selection saved. No money was charged."); st.rerun()
        st.warning("Subscription checkout is a demo only. Live M-Pesa/card charging and automatic renewal are not connected.")
        history=q("SELECT * FROM subscription_payments WHERE owner_id=? ORDER BY id DESC",(uid,))
        if history:
            st.subheader("Subscription history")
            st.dataframe(pd.DataFrame([{"Plan":x["plan"],"Amount":money(x["amount"]),"Method":x["method"],"Status":x["status"],"Date":x["created_at"][:10]} for x in history]),use_container_width=True,hide_index=True)
    elif page=="Reports":
        st.title("Reports")
        rows=q("""SELECT p.*,t.name FROM payments p JOIN tenants t ON p.tenant_id=t.id
                  WHERE p.owner_id=? ORDER BY p.paid_on DESC""",(uid,))
        if rows:
            df=pd.DataFrame([{"Date":x["paid_on"],"Tenant":x["name"],"Month":x["period"],"Amount (KSh)":x["amount"],"Method":x["method"],"Reference":x["reference"]} for x in rows])
            st.dataframe(df,use_container_width=True,hide_index=True)
            st.download_button("Download payments CSV",df.to_csv(index=False).encode("utf-8"),"rentwise-payments.csv","text/csv")
            st.bar_chart(df.groupby("Month")["Amount (KSh)"].sum())
        else: st.info("Payment records will appear here.")

def tenant_portal():
    st.title("RentWise tenant portal")
    st.caption("Tenant self-service portal — demo access")
    st.info("The landlord creates tenant records. A secure tenant login and account invitation flow still needs to be connected.")
    st.write("In this starter build, tenants do not yet have independent login credentials. The landlord can record rent payments, create utility bills, and manage conversations from the landlord account.")

def main():
    st.set_page_config(page_title="RentWise",page_icon="🏠",layout="wide")
    st.markdown("""<style>
    :root { --rw-blue:#2563EB; --rw-purple:#7C3AED; --rw-teal:#0D9488; --rw-orange:#F97316; --rw-ink:#172554; }
    .stApp { background:linear-gradient(135deg,#F7FAFF 0%,#F5F3FF 48%,#F0FDFA 100%); }
    .block-container { padding-top:2rem; max-width:1200px; }
    h1,h2,h3 { color:var(--rw-ink); } h1 { letter-spacing:-.035em; }
    [data-testid="stMetric"] { background:linear-gradient(135deg,#fff 0%,#EEF4FF 100%); border:1px solid #DCE7FF; border-left:5px solid var(--rw-blue); padding:16px 18px; border-radius:16px; box-shadow:0 5px 18px rgba(37,99,235,.08); }
    [data-testid="stMetricLabel"] { color:#52627D; font-weight:650; } [data-testid="stMetricValue"] { color:#1D3B8B; font-weight:800; }
    .stButton>button,.stFormSubmitButton>button { background:linear-gradient(100deg,var(--rw-blue),var(--rw-purple)); color:white; border:0; border-radius:12px; font-weight:700; padding:.55rem 1rem; box-shadow:0 5px 14px rgba(91,83,220,.18); transition:transform .15s ease; }
    .stButton>button:hover,.stFormSubmitButton>button:hover { color:white; transform:translateY(-2px); border:0; }
    [data-testid="stSidebar"] { background:linear-gradient(180deg,#172554 0%,#312E81 58%,#134E4A 100%); }
    [data-testid="stSidebar"] * { color:#F8FAFC !important; }
    [data-testid="stTabs"] button[role="tab"][aria-selected="true"] { color:var(--rw-blue); border-bottom:3px solid var(--rw-orange); font-weight:800; }
    [data-testid="stDataFrame"],[data-testid="stTable"] { border:1px solid #E1E8F5; border-radius:14px; overflow:hidden; }
    [data-testid="stAlert"] { border-radius:14px; } footer { visibility:hidden; }
    </style>""",unsafe_allow_html=True)
    if not current_user():
        login_panel()
        return
    user=current_user()
    with st.sidebar:
        portal=st.radio("Portal",["Landlord","Tenant"])
    if portal=="Landlord":
        landlord_pages(user)
    else:
        tenant_portal()

if __name__=="__main__":
    main()
