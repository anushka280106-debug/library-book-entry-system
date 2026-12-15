from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify, send_from_directory
from flask_mail import Mail, Message
import random, smtplib
import sqlite3
import os
import csv
import time, re
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail as SGMail
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta,date
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from apscheduler.schedulers.background import BackgroundScheduler
import psycopg2
import pytz
import traceback
import gspread

from oauth2client.service_account import ServiceAccountCredentials

app = Flask(__name__)
app.secret_key ="secret123"



@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory('uploads', filename)

# File Uploading
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# -------------------- App Config --------------------
app.secret_key = "super-secret-key"  # Change to something secure
app.config['UPLOAD_FOLDER'] = 'static/signatures'

DB_PATH=os.path.join(os.path.dirname(__file__),"library.db")
# -------------------- Database --------------------
DB_PATH = 'library.db'

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

# -------------------- Routes --------------------
@app.route('/')
def home():
    return render_template('index.html')



# ---------- SendGrid Config ----------
SENDGRID_API_KEY = 'YOUR_SENDGRID_API_KEY'  # Replace with your SendGrid API key
FROM_EMAIL = 'library@system.com'           # Must be verified in SendGrid

# ---------- DB Connection ----------
def get_db_connection():
    conn = sqlite3.connect('library.db')
    conn.row_factory = sqlite3.Row
    return conn


# -------------------- Login --------------------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username_or_email = request.form['username']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM users WHERE (username = ? OR email = ?) AND password = ?",
            (username_or_email, username_or_email, password)
        )
        user = cursor.fetchone()
        conn.close()

        if user:
            session['username'] = user['username']
            return redirect('/dashboard')
        else:
            return render_template('login.html', error='Invalid credentials')

    return render_template('login.html')


def send_email(to_email, subject, message):
    sender_email = "anushka280106@gmail.com"         # Replace with your email
    sender_password = "ktuvegsgglxslpwe"         # Replace with your email app password

    try:
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(sender_email, sender_password)
            email_message = f"Subject: {subject}\n\n{message}"
            server.sendmail(sender_email, to_email, email_message)
        print(f"OTP email sent to {to_email}")
    except Exception as e:
        print(f"Error sending email: {e}")

# -------------------- Forgot Password --------------------
@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form['email'].strip()

        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE LOWER(email) = LOWER(?)', (email.lower(),)).fetchone()
        conn.close()

        if user:
            otp = str(random.randint(100000, 999999))
            session['otp'] = otp
            session['email'] = email

            send_email(email, 'Your OTP for Password Reset', f'Your OTP is {otp}')
            flash('OTP sent to your email. Please check.', 'info')
            return redirect(url_for('reset_password'))
        else:
            flash('Email not found', 'error')
            return redirect(url_for('forgot_password'))
    return render_template('forgot_password.html')

# -------------------- Reset Password --------------------
@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    if request.method == 'POST':
        entered_otp = request.form['otp']
        new_password = request.form['new_password']

        if 'otp' not in session or 'email' not in session:
            flash('Session expired. Please try forgot password again.', 'error')
            return redirect(url_for('forgot_password'))

        if entered_otp == session['otp']:
            email = session['email']
            conn = get_db_connection()
            conn.execute('UPDATE users SET password = ? WHERE email = ?', (new_password, email))
            conn.commit()
            conn.close()

            session.pop('otp')
            session.pop('email')

            flash('Password changed successfully! You can now login.', 'success')
            return redirect(url_for('login'))
        else:
            flash('Incorrect OTP. Please try again.', 'error')
            return redirect(url_for('reset_password'))
    return render_template('reset_password.html')


# -------------------- Register --------------------
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']          # get email from form
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                           (username, email, password))  # include email here
            conn.commit()
            session['username'] = username
            return redirect('/dashboard')
        except sqlite3.IntegrityError:
            return render_template('register.html', error="Username or Email already exists")
        finally:
            conn.close()

    return render_template('register.html')

# ---------- Dashboard ----------
@app.route('/dashboard')
def dashboard():
    if 'username' not in session:
        return redirect('/login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # Total entered + uploaded books
    cursor.execute('SELECT COUNT(*) FROM books')
    entered_count = cursor.fetchone()[0]

    cursor.execute('SELECT COUNT(*) FROM upload_books')
    uploaded_count = cursor.fetchone()[0]

    total_books = entered_count + uploaded_count

    # ✅ Issued but not returned
    cursor.execute("""
        SELECT COUNT(*) FROM book_issues bi
        WHERE NOT EXISTS (
            SELECT 1 FROM book_returns br
            WHERE br.book_id = bi.book_id AND br.user_id = bi.user_id
        )
    """)
    issued_books = cursor.fetchone()[0]

    # ✅ Returned books count
    cursor.execute("SELECT COUNT(*) FROM book_returns")
    returned_books = cursor.fetchone()[0]

    conn.close()

    return render_template('dashboard.html',
                           total_books=total_books,
                           issued_books=issued_books,   # only active issues now
                           returned_books=returned_books,
                           not_returned_books=issued_books)  # same as issued_books now
# ---------- Not Returned Books Table ----------
@app.route('/not-returned')
def not_returned():
    if 'username' not in session:
        return redirect('/login')

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT bi.rowid AS sno, bi.book_id AS acc, bi.book_title, bi.user_id, bi.student_name
        FROM book_issues bi
        WHERE NOT EXISTS (
            SELECT 1 FROM book_returns br
            WHERE br.book_id = bi.book_id AND br.user_id = bi.user_id
        )
    """)
    books = cursor.fetchall()
    conn.close()

    return render_template('not_returned.html', books=books)
# ---------- Book Entry Options ----------
@app.route("/book_entry")
def book_entry():
    return render_template("book_entry.html")   # Shows Upload / Enter options

# ---------- All Books View ----------
@app.route("/all_books")
def all_books():
    # fetch both entered and uploaded book counts if needed
    return render_template("all_books.html")   # Shows table with all books

# ---------- Normal Entry Form page ----------
@app.route('/entry_form')
def entry_form():
    return render_template('entry_form.html')


# ---------- Purchase Entry ----------
@app.route("/purchase_entry", methods=["GET", "POST"])
def purchase_entry():
    if request.method == "POST":
        book_id = request.form["book_id"]
        book_name = request.form["book_name"]
        author = request.form["author"]
        publisher = request.form["publisher"]
        edition = request.form["edition"]
        isbn = request.form["isbn"]
        category = request.form["category"]
        location = request.form["location"]
        price = request.form["price"]
        discount_percent = request.form["discount_percent"]
        discount_value = request.form["discount_value"]
        purchase_date = request.form["purchase_date"]
        address = request.form["address"]

        conn = get_db_connection()
        conn.execute("""
            INSERT INTO books 
            (book_id, book_name, author, publisher, edition, isbn, category, location, 
             price, discount_percent, discount_value, purchase_date, address)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (book_id, book_name, author, publisher, edition, isbn, category, location,
              price, discount_percent, discount_value, purchase_date, address))
        conn.commit()
        conn.close()

        # ✅ After successful insert, go to dashboard
        return redirect(url_for("dashboard"))

    # ✅ For GET request → just show form
    return render_template("purchase_entry.html")


# ---------- Upload File ----------
@app.route("/upload_entry", methods=["GET", "POST"])
def upload_entry():
    if request.method == "POST":
        file = request.files.get("file")
        if file and file.filename.endswith(".csv"):
            if not os.path.exists("uploads"):
                os.makedirs("uploads")
            filepath = os.path.join("uploads", file.filename)
            file.save(filepath)

            conn = get_db_connection()
            cursor = conn.cursor()

            with open(filepath, "r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)

                print("CSV Headers:", reader.fieldnames)  # debug

                for row in reader:
                    row = {k.strip(): v.strip() for k, v in row.items() if v}

                    acc_value = row.get("Acc", "")
                    if not acc_value:
                        print("Skipping row → missing Acc:", row)
                        continue

                    cursor.execute("""
                        INSERT INTO upload_books
                        (Sno, Acc, BookName, Author, Publisher, QUANTITY, Price, Gross, DisPercent, Discount_value, NetValue)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        row.get("S.no", ""),
                        acc_value,
                        row.get("Book Name", ""),
                        row.get("Author", ""),
                        row.get("Publisher", ""),
                        row.get("QUANTITY", ""),
                        row.get("Price", ""),
                        row.get("Gross", ""),
                        row.get("Dis%", ""),
                        row.get("Discount_value", ""),
                        row.get("Net Value", "")
                    ))
                    print(f"Inserted Acc: {acc_value}")

            conn.commit()
            conn.close()
            print("CSV uploaded successfully")
            return redirect(url_for("upload_entry"))

    return render_template("upload_entry.html")



# -------------------------
# Book Entry Options Page
# -------------------------
@app.route("/book_entry")
def book_entry():
    return render_template("book_entry.html")


# -------------------------
# QR Scan Page
# -------------------------
@app.route("/qr_scan")
def qr_scan():
    return render_template("qr_scan.html")


# -------------------------
# Process QR Code
# -------------------------
@app.route("/process_qr", methods=["POST"])
def process_qr():
    data = request.get_json()
    qr_value = data.get("qr_data")

    conn = sqlite3.connect("library.db")
    cur = conn.cursor()

    cur.execute("INSERT INTO books (book_id) VALUES (?)", (qr_value,))
    conn.commit()
    conn.close()

    return jsonify({"message": f"QR {qr_value} saved successfully!"})


# Dummy routes so your buttons work
@app.route("/entry_form")
def entry_form():
    return "Entry Form Page"

@app.route("/upload_entry")
def upload_entry():
    return "Upload CSV Page"

@app.route("/dashboard")
def dashboard():
    return "Dashboard Page"




# ---------- View Entered Books Table ----------
@app.route("/entered_books")
def entered_books():
    search = request.args.get('search', '').strip()  # optional search
    conn = get_db_connection()
    cursor = conn.cursor()

    if search:
        cursor.execute("SELECT * FROM books WHERE book_name LIKE ?", ('%' + search + '%',))
    else:
        cursor.execute("SELECT * FROM books")

    books = cursor.fetchall()  # must match template variable
    conn.close()
    return render_template("enteredbooks.html", books=books)


# ---------- View Uploaded Books Table ----------
@app.route("/upload_books")
def upload_books():
    search = request.args.get('search', '').strip()
    conn = get_db_connection()
    cursor = conn.cursor()

    if search:
        cursor.execute("SELECT * FROM upload_books WHERE BookName LIKE ?", ('%' + search + '%',))
    else:
        cursor.execute("SELECT * FROM upload_books")

    books = cursor.fetchall()
    conn.close()
    return render_template("uploadedbooks.html", books=books)




# ----------------- Google Sheet Setup -----------------
scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
creds = ServiceAccountCredentials.from_json_keyfile_name("credentials.json", scope)
client = gspread.authorize(creds)
sheet = client.open("Library Issues").worksheet("Sheet1")





# --------- Admin Gmail ----------
ADMIN_EMAIL = "anushka280106@gmail.com"
APP_PASSWORD = "ktuvegsgglxslpwe"  # Gmail App Password

CSV_FILE = "students.csv"  # CSV auto-sync

# --------- DB Connection ----------
def get_db_connection():
    conn = sqlite3.connect('library.db')
    conn.row_factory = sqlite3.Row
    return conn

# --------- Email sending ----------
def send_email(to_email, subject, body):
    try:
        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"] = ADMIN_EMAIL
        msg["To"] = to_email

        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(ADMIN_EMAIL, APP_PASSWORD)
            server.send_message(msg)

        print(f"Email sent to {to_email} with subject: {subject}")
    except Exception as e:
        print(f"Error sending email to {to_email}:", e)

# --------- Issue Email ----------
def send_issue_email(to_email, student_name, book_title, issue_date, return_date):
    subject = "📖 Book Issued Successfully"
    body = f"""
Hello {student_name}👋,

Your book "{book_title}" has been issued successfully🤗.

📅 Issue Date: {issue_date}
📅 Return Date: {return_date}

Please make sure to return the book on time⌚.

Regards,
Library Admin
"""
    send_email(to_email, subject, body)

# --------- Return Reminder Email ----------
def send_return_email(to_email, student_name, book_title, issue_date, return_date):
    subject = "📚 Return Reminder: Book Due Today"
    body = f"""
Hello {student_name},

This is a friendly reminder that today is the return date for your borrowed book:

📖 Book Title: {book_title}
📅 Issue Date: {issue_date}
📅 Return Date: {return_date}

Kindly return the book today to avoid any late fines.

Thank you for using our library services❤!

Regards,
Library Admin
"""
    send_email(to_email, subject, body)

# --------- DB → CSV Sync ----------
def update_csv_from_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT student_name, email, book_title, issue_date, return_date FROM book_issues")
    rows = cursor.fetchall()
    conn.close()

    with open(CSV_FILE, "w", newline="", encoding="utf-8") as csvfile:
        writer = csv.writer(csvfile)
        # Header
        writer.writerow(["Student Name", "Student Email", "Book", "Issue Date", "Return Date", "Reminder Sent"])
        for row in rows:
            writer.writerow([row["student_name"], row["email"], row["book_title"], row["issue_date"], row["return_date"], "No"])

# --------- Scheduler for Return Emails ----------
scheduler = BackgroundScheduler()
scheduler.start()

def send_return_reminders():
    today_str = date.today().strftime("%Y-%m-%d")
    students = []

    # Read CSV
    if not os.path.exists(CSV_FILE):
        return  # CSV not yet created
    with open(CSV_FILE, newline="", encoding="utf-8") as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            students.append(row)

    # Check return date & send mail
    for student in students:
        if student["Return Date"] == today_str and student["Reminder Sent"] != "Yes":
            send_return_email(student["Student Email"], student["Student Name"],
                              student["Book"], student["Issue Date"], student["Return Date"])
            student["Reminder Sent"] = "Yes"

    # Update CSV
    with open(CSV_FILE, "w", newline="", encoding="utf-8") as csvfile:
        fieldnames = ["Student Name", "Student Email", "Book", "Issue Date", "Return Date", "Reminder Sent"]
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        for student in students:
            writer.writerow(student)

# Schedule daily at 10 AM
scheduler.add_job(send_return_reminders, 'cron', hour=12, minute=0)

## --------- Book Issue Route ----------
# --------- Book Issue Route ----------
@app.route('/book-issue', methods=['GET', 'POST'])
def book_issue():
    book_title = ''
    show_title = False
    success_message = None
    redirect_to = "/dashboard"

    if request.method == 'POST':
        # -------- Get Book Title --------
        if 'get_title' in request.form:
            book_id = request.form.get('book_id', '')
            if book_id:
                conn = get_db_connection()
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT book_name AS title FROM books WHERE book_id=?
                    UNION
                    SELECT BookName AS title FROM upload_books WHERE Acc=?
                """, (book_id, book_id))
                row = cursor.fetchone()
                book_title = row['title'] if row else ''
                conn.close()
                show_title = True

        # -------- Submit Book Issue -------
        elif 'submit' in request.form:
            student_name = request.form.get('username', '')
            user_id = request.form.get('user_id', '')
            email = request.form.get('email', '')
            book_id = request.form.get('book_id', '')

            # Get book title from DB using book_id
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT book_name AS title FROM books WHERE book_id=?
                UNION
                SELECT BookName AS title FROM upload_books WHERE Acc=?
            """, (book_id, book_id))
            row = cursor.fetchone()
            book_title = row['title'] if row else 'Unknown Title'
            conn.close()

            issue_date = request.form.get('issue_date', '')
            return_date = request.form.get('return_date', '')

            # -------- Handle Proof File Upload --------
            proof_file = request.files.get('proof')
            proof_filename = None
            upload_path = os.path.join('static', 'uploads')

            if not os.path.exists(upload_path):
                os.makedirs(upload_path)

            if proof_file and proof_file.filename != '':
                proof_filename = secure_filename(proof_file.filename)
                proof_file.save(os.path.join(upload_path, proof_filename))

            # -------- Insert into DB --------
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO book_issues
                (book_id, student_name, user_id, email, book_title, issue_date, return_date, proof)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (book_id, student_name, user_id, email, book_title, issue_date, return_date, proof_filename))
            conn.commit()
            conn.close()

            # -------- Update CSV automatically --------
            update_csv_from_db()

            # -------- Send immediate issue email --------
            send_issue_email(email, student_name, book_title, issue_date, return_date)

            # -------- Success message + popup --------
            success_message = "✅ Book issued successfully!"
            show_title = True

    return render_template('book_issue.html',
                           book_title=book_title,
                           show_title=show_title,
                           success_message=success_message,
                           redirect_to="/dashboard")
                           
# -------------------- View All Issued Books --------------------
@app.route('/issued_books')
def issued_books():
    issue_date = request.args.get('issue_date', '').strip()
    user_id = request.args.get('user_id', '').strip()
    student_name = request.args.get('student_name', '').strip()

    conn = get_db_connection()
    cursor = conn.cursor()

    # ✅ Base query (issued but not returned yet)
    query = """
        SELECT * FROM book_issues bi
        WHERE NOT EXISTS (
            SELECT 1 FROM book_returns br
            WHERE br.book_id = bi.book_id AND br.user_id = bi.user_id
        )
    """
    params = []

    # ✅ Add filters if provided
    if issue_date:
        query += " AND bi.issue_date = ?"
        params.append(issue_date)
    if user_id:
        query += " AND bi.user_id LIKE ?"
        params.append(f"%{user_id}%")
    if student_name:
        query += " AND bi.student_name LIKE ?"
        params.append(f"%{student_name}%")

    cursor.execute(query, params)
    rows = cursor.fetchall()

    issued_books = []
    for row in rows:
        issued_books.append({
            'id': row['id'],
            'user_id': row['user_id'],
            'student_name': row['student_name'],
            'book_id': row['book_id'],
            'book_title': row['book_title'],
            'issue_date': row['issue_date'],
            'return_date': row['return_date'],  # may be empty here
            'proof': row['proof'],
            'email': row['email']
        })

    conn.close()
    return render_template('issued_books.html', issued_books=issued_books)


# -------------------- Book Return --------------------
@app.route('/book-return', methods=['GET', 'POST'])
def book_return():
    book_id = ''
    book_title = ''
    user_id = ''

    if request.method == 'POST':
        action = request.form.get('action')  # Which button clicked?
        book_id = request.form['book_id']

        if action == "get_details":
            # Fetch book title and user id from book_issues table
            conn = get_db_connection()
            row = conn.execute(
                '''SELECT user_id, book_title 
                   FROM book_issues 
                   WHERE book_id = ?''',
                (book_id,)
            ).fetchone()
            conn.close()

            if row:
                user_id = row['user_id']
                book_title = row['book_title']

            return render_template('book_return.html',
                                   book_id=book_id,
                                   user_id=user_id,
                                   book_title=book_title)

        else:
            # Final return submit
            user_id = request.form['user_id']
            book_title = request.form['book_title']
            return_date = request.form['return_date']

            conn = get_db_connection()
            conn.execute(
                'INSERT INTO book_returns (book_id, book_title, user_id, return_date) VALUES (?, ?, ?, ?)',
                (book_id, book_title, user_id, return_date)
            )
            conn.commit()
            conn.close()

            return redirect('/dashboard')

    return render_template('book_return.html',
                           book_id=book_id,
                           user_id=user_id,
                           book_title=book_title)

# Returned details
@app.route('/returned_books')
def returned_books():
    return_date = request.args.get('return_date', '').strip()
    conn = get_db_connection()
    cursor = conn.cursor()

    if return_date:
        cursor.execute("SELECT * FROM book_returns WHERE return_date = ?", (return_date,))
    else:
        cursor.execute("SELECT * FROM book_returns")

    books = cursor.fetchall()
    conn.close()
    return render_template('returned_books.html', books=books)

# User Id Shows
@app.route('/get_user_id')
def get_user_id():
    book_id = request.args.get('book_id')
    conn = get_db_connection()
    user = conn.execute('SELECT user_id FROM book_issue WHERE book_id = ?', (book_id,)).fetchone()
    conn.close()
    if user:
        return {'user_id': user['user_id']}
    else:
        return {'user_id': None}

# ---------- Book Report ----------
@app.route('/report')
def book_report():
    if 'username' not in session:
        return redirect('/login')

    conn = get_db_connection()
    cursor = conn.cursor()

    # Fetch all book issues
    cursor.execute("SELECT * FROM book_issues")
    rows = cursor.fetchall()

    records = []
    for row in rows:
        records.append({
            'id': row['id'],
            'user_id': row['user_id'],
            'student_name': row['student_name'],
            'book_id': row['book_id'],
            'book_title': row['book_title'],
            'issue_date': row['issue_date'],
            'return_date': row['return_date'],
            'proof': row['proof'],
            'email': row['email']
        })

    conn.close()
    # Pass all records to HTML for client-side filtering
    return render_template("book_report.html", records=records)
# -------------------- Show Logout Confirmation Page --------------------
@app.route('/logout')
def logout_page():
    return render_template('logout.html')  # Show confirmation

# -------------------- Perform Logout After Confirmation --------------------
@app.route('/logout_confirm')
def logout_confirm():
    session.pop('username', None)
    return redirect('/')

# -------------------- Run --------------------
if __name__ == '__main__':
    app.run(debug=True)