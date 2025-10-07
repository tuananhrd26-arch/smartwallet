import sqlite3
from datetime import date
import pandas as pd
import streamlit as st

DB_PATH = "smartwallet.db"

# ========== DB helpers ==========
def connect_db():
    return sqlite3.connect(DB_PATH, check_same_thread=False)

def init_db_if_needed():
    conn = connect_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS accounts(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            yearly_limit REAL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS transactions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT,
            account_id INTEGER,
            type TEXT,
            amount REAL,
            description TEXT
        )
    """)
    # Nạp 4 tài khoản mặc định nếu chưa có
    cur.execute("SELECT COUNT(*) FROM accounts")
    if cur.fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO accounts(name, yearly_limit) VALUES(?, ?)",
            [("Chi tiêu", 1_000_000_000),
             ("Tiết kiệm", 1_000_000_000),
             ("Dự phòng", 1_000_000_000),
             ("Học phí", 1_000_000_000)]
        )
    conn.commit()
    conn.close()

def df_accounts():
    with connect_db() as conn:
        return pd.read_sql_query("SELECT id, name, yearly_limit FROM accounts ORDER BY id", conn)

def df_transactions(year=None):
    q = "SELECT id, date, account_id, type, amount, description FROM transactions"
    params = ()
    if year:
        q += " WHERE substr(date,1,4) = ?"
        params = (str(year),)
    with connect_db() as conn:
        return pd.read_sql_query(q, conn, params=params)

def add_transaction(date_str, account_id, tx_type, amount, desc):
    with connect_db() as conn:
        conn.execute("""INSERT INTO transactions(date, account_id, type, amount, description)
                        VALUES (?, ?, ?, ?, ?)""",
                     (date_str, int(account_id), tx_type, float(amount), desc))
        conn.commit()

def import_csv(file):
    df = pd.read_csv(file)
    required = {"date","account","type","amount","description"}
    if not required.issubset(df.columns):
        missing = required - set(df.columns)
        raise ValueError(f"Thiếu cột: {', '.join(missing)}")
    with connect_db() as conn:
        conn.executemany("""INSERT INTO transactions(date, account_id, type, amount, description)
                            VALUES (?, ?, ?, ?, ?)""",
                         df[["date","account","type","amount","description"]].itertuples(index=False))
        conn.commit()

def totals_by_account(year):
    with connect_db() as conn:
        q = """
        SELECT a.id, a.name,
               COALESCE(SUM(CASE WHEN t.type='credit' THEN t.amount END),0) AS thu,
               COALESCE(SUM(CASE WHEN t.type='debit'  THEN t.amount END),0) AS chi,
               a.yearly_limit AS han_muc
        FROM accounts a
        LEFT JOIN transactions t ON a.id = t.account_id AND substr(t.date,1,4) = ?
        GROUP BY a.id, a.name, a.yearly_limit
        ORDER BY a.id
        """
        return pd.read_sql_query(q, conn, params=(str(year),))

def suggest_account(year, amount):
    tbl = totals_by_account(year)
    tbl["du_dia"] = tbl["han_muc"] - tbl["thu"]
    cand = tbl[tbl["du_dia"] >= amount].copy()
    if cand.empty:
        return None
    # ưu tiên dư địa lớn nhất, nếu hoà thì thu thấp hơn
    cand["rank"] = cand["du_dia"].rank(ascending=False, method="min")
    best = cand.sort_values(["du_dia","thu"], ascending=[False, True]).iloc[0]
    return int(best["id"]), best["name"], float(best["du_dia"])

# ========== UI ==========
st.set_page_config(page_title="SmartWallet", page_icon="💼", layout="wide")
st.title("💼 SmartWallet – Quản lý & cân bằng dòng tiền")

init_db_if_needed()
year_default = date.today().year

with st.sidebar:
    st.header("Điều hướng")
    page = st.radio("Chọn chức năng", [
        "Tổng quan",
        "Nhập CSV",
        "Thêm giao dịch",
        "Gợi ý & nhận tiền",
        "Báo cáo"
    ])

# ----- Tổng quan
if page == "Tổng quan":
    st.subheader("📒 Tài khoản")
    st.dataframe(df_accounts(), use_container_width=True)
    st.subheader("🧾 Giao dịch gần đây")
    tx = df_transactions().sort_values("date", ascending=False).head(20)
    st.dataframe(tx, use_container_width=True)

# ----- Nhập CSV
elif page == "Nhập CSV":
    st.subheader("📥 Nhập giao dịch từ CSV")
    st.caption("Định dạng cột: date, account (ID 1–4), type (credit|debit), amount, description")
    file = st.file_uploader("Chọn file CSV", type=["csv"])
    if file and st.button("Nhập dữ liệu"):
        try:
            import_csv(file)
            st.success("✅ Đã nhập dữ liệu từ CSV thành công!")
        except Exception as e:
            st.error(f"❌ Lỗi: {e}")

# ----- Thêm giao dịch
elif page == "Thêm giao dịch":
    st.subheader("➕ Thêm giao dịch thủ công")
    accdf = df_accounts()
    acc_name_to_id = {f"ID {r.id} – {r.name}": r.id for r in accdf.itertuples()}
    c1, c2, c3 = st.columns(3)
    with c1:
        ngay = st.date_input("Ngày", value=date.today())
    with c2:
        acc = st.selectbox("Tài khoản", list(acc_name_to_id.keys()))
    with c3:
        loai = st.selectbox("Loại", ["credit","debit"])
    so_tien = st.number_input("Số tiền (VNĐ)", min_value=0.0, step=1_000.0, format="%.0f")
    mo_ta = st.text_input("Mô tả", "")
    if st.button("Lưu giao dịch"):
        add_transaction(ngay.isoformat(), acc_name_to_id[acc], loai, so_tien, mo_ta)
        st.success("✅ Đã lưu giao dịch!")

# ----- Gợi ý & nhận tiền
elif page == "Gợi ý & nhận tiền":
    st.subheader("🤖 Gợi ý tài khoản & lưu nhận tiền")
    year = st.number_input("Năm", min_value=2000, max_value=3000, value=year_default, step=1)
    amount = st.number_input("Số tiền cần nhận (VNĐ)", min_value=0.0, step=1_000.0, format="%.0f")
    desc = st.text_input("Mô tả", "Nhận tiền")
    if st.button("Gợi ý"):
        best = suggest_account(year, amount)
        if best is None:
            st.error("⚠️ Không còn tài khoản nào đủ dư địa.")
        else:
            acc_id, acc_name, room = best
            st.success(f"✅ Nên nhận vào: **{acc_name}**  \nDư địa trước khi nhận: {room:,.0f} VNĐ")
            if st.button("Nhận & LƯU giao dịch"):
                add_transaction(date.today().isoformat(), acc_id, "credit", amount, desc)
                st.success("💾 ĐÃ LƯU giao dịch!")
                st.balloons()

# ----- Báo cáo
elif page == "Báo cáo":
    st.subheader("📊 Báo cáo theo năm")
    year = st.number_input("Năm", min_value=2000, max_value=3000, value=year_default, step=1)
    tbl = totals_by_account(year)
    tbl["Dư địa"] = tbl["han_muc"] - tbl["thu"]
    view = tbl[["name","thu","chi","han_muc","Dư địa"]].rename(columns={
        "name":"Tài khoản","thu":"Tổng thu (VNĐ)","chi":"Tổng chi (VNĐ)","han_muc":"Hạn mức năm (VNĐ)"
    })
    st.dataframe(view, use_container_width=True)
    st.caption("Mẹo: qua tab **Tổng quan** để xem giao dịch mới nhất.")
