from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from pymongo import MongoClient, ASCENDING
from bson.objectid import ObjectId
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
from collections import Counter

app = Flask(__name__)
app.secret_key = "supersecretkey"

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

client = MongoClient("mongodb://localhost:27017/")
db = client["college_resource_manager"]

users_col = db["users"]
bookings_col = db["bookings"]

bookings_col.create_index(
    [("resource", ASCENDING), ("date", ASCENDING), ("slot_index", ASCENDING)],
    unique=True
)

SLOT_START = [9, 10.25, 11.5, 13, 14.75, 16]


def bootstrap_admin():
    admin = users_col.find_one({"username": "admin"})
    if not admin:
        users_col.insert_one({
            "username": "admin",
            "password": generate_password_hash("admin123"),
            "role": "admin"
        })


bootstrap_admin()


def current_user():
    return session.get("user")


def current_role():
    return session.get("role")


def login_required():
    return "user" in session


def admin_required():
    return "user" in session and session.get("role") == "admin"


def slot_datetime(date_str, start_hour):
    d = datetime.strptime(date_str, "%Y-%m-%d")
    hour = int(start_hour)
    minute = int(round((start_hour - hour) * 60))
    return d.replace(hour=hour, minute=minute, second=0, microsecond=0)


def booking_to_json(b):
    return {
        "id": str(b["_id"]),
        "username": b["username"],
        "resource": b["resource"],
        "date": b["date"],
        "slot_index": b["slot_index"],
        "slot_label": b["slot_label"],
        "status": b.get("status", "Booked"),
        "created_at": b.get("created_at", "")
    }


@app.route("/")
def login_page():
    return render_template("login.html")


@app.route("/signup")
def signup_page():
    return render_template("signup.html")


@app.route("/home")
def home():
    return render_template(
        "main.html",
        username=current_user(),
        role=current_role()
    )


@app.route("/dashboard")
def dashboard():
    if not admin_required():
        return redirect(url_for("login_page"))
    return render_template("dashboard.html", username=current_user(), role=current_role())


@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "").strip()

    if len(username) < 3:
        return "Username must be at least 3 characters."

    if len(password) < 6:
        return "Password must be at least 6 characters."

    user = users_col.find_one({"username": username})

    if not user:
        return "User not found."

    if not check_password_hash(user["password"], password):
        return "Incorrect password."

    session["user"] = user["username"]
    session["role"] = user["role"]

    if user["role"] == "admin":
        return redirect(url_for("admin_dashboard"))

    return redirect(url_for("booking_page"))


@app.route("/signup", methods=["POST"])
def signup():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "").strip()

    if len(username) < 3:
        return "Username must be at least 3 characters."

    if len(password) < 6:
        return "Password must be at least 6 characters."

    existing = users_col.find_one({"username": username})

    if existing:
        return "Username already exists."

    users_col.insert_one({
        "username": username,
        "password": generate_password_hash(password),
        "role": "user"
    })

    return redirect(url_for("login_page"))


@app.route("/reset-password", methods=["POST"])
def reset_password():
    username = request.form.get("username", "").strip()
    new_password = request.form.get("new_password", "").strip()

    if not username or not new_password:
        return "Username and new password are required."

    user = users_col.find_one({"username": username})
    if not user:
        return "User not found."

    users_col.update_one(
        {"username": username},
        {"$set": {"password": generate_password_hash(new_password)}}
    )
    return redirect(url_for("login_page"))


@app.route("/booking")
def booking_page():
    if not login_required():
        return redirect(url_for("login_page"))
    return render_template(
        "index.html",
        username=current_user(),
        role=current_role()
    )


@app.route("/admin")
def admin_dashboard():
    if not admin_required():
        return redirect(url_for("login_page"))
    return render_template(
        "admin.html",
        username=current_user(),
        role=current_role()
    )


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    response = redirect(url_for("login_page"))
    response.delete_cookie("session")
    return response


@app.route("/admin/reset_password", methods=["POST"])
def admin_reset_password():
    if not admin_required():
        return "Admin only."

    username = request.form.get("username", "").strip()
    new_password = request.form.get("password", "").strip()

    if len(new_password) < 6:
        return "Password must be at least 6 characters."

    user = users_col.find_one({"username": username})
    if not user:
        return "User not found."

    users_col.update_one(
        {"username": username},
        {"$set": {"password": generate_password_hash(new_password)}}
    )

    return redirect(url_for("admin_dashboard"))


@app.route("/api/me")
def api_me():
    if not login_required():
        return jsonify({"logged_in": False}), 401
    return jsonify({
        "logged_in": True,
        "username": current_user(),
        "role": current_role()
    })


@app.route("/api/bookings", methods=["GET"])
def api_get_bookings():
    if not login_required():
        return jsonify({"error": "Login required"}), 401

    resource = request.args.get("resource", "").strip()
    date_str = request.args.get("date", "").strip()

    if not resource or not date_str:
        return jsonify({"bookings": []})

    docs = list(
        bookings_col.find({"resource": resource, "date": date_str})
        .sort("slot_index", ASCENDING)
    )

    return jsonify({
        "bookings": [booking_to_json(b) for b in docs],
        "username": current_user(),
        "role": current_role()
    })


@app.route("/api/bookings", methods=["POST"])
def api_create_booking():
    if not login_required():
        return jsonify({"error": "Login required"}), 401

    data = request.get_json(force=True)
    resource = str(data.get("resource", "")).strip()
    date_str = str(data.get("date", "")).strip()
    slot_index = data.get("slot_index")
    slot_label = str(data.get("slot_label", "")).strip()

    if not resource or not date_str or slot_index is None or slot_label == "":
        return jsonify({"error": "Missing booking data"}), 400

    try:
        slot_index = int(slot_index)
        if slot_index < 0 or slot_index >= len(SLOT_START):
            return jsonify({"error": "Invalid slot"}), 400
    except ValueError:
        return jsonify({"error": "Invalid slot"}), 400

    user_daily_count = bookings_col.count_documents({
        "username": current_user(),
        "date": date_str
    })

    if user_daily_count >= 3:
        return jsonify({"error": "Daily booking limit reached (max 3 per day)"}), 400

    start = slot_datetime(date_str, SLOT_START[slot_index])
    if datetime.now() > start:
        return jsonify({"error": "Slot time already passed"}), 400

    existing = bookings_col.find_one({
        "resource": resource,
        "date": date_str,
        "slot_index": slot_index
    })
    if existing:
        return jsonify({"error": "Slot already booked"}), 409

    bookings_col.insert_one({
        "username": current_user(),
        "resource": resource,
        "date": date_str,
        "slot_index": slot_index,
        "slot_label": slot_label,
        "status": "Booked",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })

    return jsonify({"message": "Slot booked successfully"}), 201


@app.route("/api/bookings/cancel", methods=["POST"])
def api_cancel_booking():
    if not login_required():
        return jsonify({"error": "Login required"}), 401

    data = request.get_json(force=True)
    booking_id = str(data.get("booking_id", "")).strip()

    if not booking_id:
        return jsonify({"error": "Booking id required"}), 400

    booking = bookings_col.find_one({"_id": ObjectId(booking_id)})
    if not booking:
        return jsonify({"error": "Booking not found"}), 404

    is_owner = booking["username"] == current_user()
    is_admin = current_role() == "admin"

    if not is_owner and not is_admin:
        return jsonify({"error": "Not allowed"}), 403

    if not is_admin:
        start = slot_datetime(booking["date"], SLOT_START[booking["slot_index"]])
        cancel_limit = start - timedelta(hours=1)
        if datetime.now() > cancel_limit:
            return jsonify({"error": "Cancellation closed 1 hour before slot"}), 400

    bookings_col.delete_one({"_id": booking["_id"]})
    return jsonify({"message": "Booking cancelled"})


@app.route("/api/admin/users", methods=["GET"])
def api_admin_users():
    if not admin_required():
        return jsonify({"error": "Admin only"}), 403

    users = list(users_col.find({}, {"password": 0}).sort("username", ASCENDING))
    return jsonify([
        {
            "id": str(u["_id"]),
            "username": u["username"],
            "role": u["role"]
        }
        for u in users
    ])


@app.route("/api/admin/users/<username>", methods=["DELETE"])
def api_admin_delete_user(username):
    if not admin_required():
        return jsonify({"error": "Admin only"}), 403

    if username == "admin":
        return jsonify({"error": "Cannot delete default admin"}), 400

    users_col.delete_one({"username": username})
    bookings_col.delete_many({"username": username})
    return jsonify({"message": "User deleted"})


@app.route("/api/admin/bookings", methods=["GET"])
def api_admin_bookings():
    if not admin_required():
        return jsonify({"error": "Admin only"}), 403

    docs = list(bookings_col.find({}).sort([
        ("date", ASCENDING),
        ("resource", ASCENDING),
        ("slot_index", ASCENDING)
    ]))
    return jsonify([booking_to_json(b) for b in docs])


@app.route("/api/admin/bookings/<booking_id>/status", methods=["PUT"])
def api_admin_update_booking_status(booking_id):
    if not admin_required():
        return jsonify({"error": "Admin only"}), 403

    data = request.get_json(force=True)
    status = str(data.get("status", "")).strip()

    if status not in ["Booked", "Approved", "Rejected"]:
        return jsonify({"error": "Invalid status"}), 400

    bookings_col.update_one(
        {"_id": ObjectId(booking_id)},
        {"$set": {"status": status}}
    )
    return jsonify({"message": "Status updated"})


@app.route("/api/admin/bookings/<booking_id>", methods=["DELETE"])
def api_admin_delete_booking(booking_id):
    if not admin_required():
        return jsonify({"error": "Admin only"}), 403

    bookings_col.delete_one({"_id": ObjectId(booking_id)})
    return jsonify({"message": "Booking deleted"})


@app.route("/api/admin/reset-bookings", methods=["POST"])
def api_admin_reset_bookings():
    if not admin_required():
        return jsonify({"error": "Admin only"}), 403

    bookings_col.delete_many({})
    return jsonify({"message": "All bookings deleted"})


@app.route("/api/admin/stats", methods=["GET"])
def api_admin_stats():
    if not admin_required():
        return jsonify({"error": "Admin only"}), 403

    total_users = users_col.count_documents({"role": "user"})
    total_bookings = bookings_col.count_documents({})
    approved = bookings_col.count_documents({"status": "Approved"})
    rejected = bookings_col.count_documents({"status": "Rejected"})
    pending = bookings_col.count_documents({"status": "Booked"})

    return jsonify({
        "total_users": total_users,
        "total_bookings": total_bookings,
        "approved": approved,
        "rejected": rejected,
        "pending": pending
    })


@app.route("/api/admin/dashboard-data", methods=["GET"])
def api_admin_dashboard_data():
    if not admin_required():
        return jsonify({"error": "Admin only"}), 403

    bookings = list(bookings_col.find({}))

    total_bookings = len(bookings)
    approved = sum(1 for b in bookings if b.get("status") == "Approved")
    rejected = sum(1 for b in bookings if b.get("status") == "Rejected")
    pending = sum(1 for b in bookings if b.get("status") == "Booked")

    resource_counts = Counter(b.get("resource", "Unknown") for b in bookings)
    user_counts = Counter(b.get("username", "Unknown") for b in bookings)
    date_counts = Counter(b.get("date", "Unknown") for b in bookings)

    top_users = sorted(user_counts.items(), key=lambda x: x[1], reverse=True)[:5]

    return jsonify({
        "summary": {
            "total_bookings": total_bookings,
            "approved": approved,
            "rejected": rejected,
            "pending": pending
        },
        "resource_counts": {
            "labels": list(resource_counts.keys()),
            "values": list(resource_counts.values())
        },
        "date_counts": {
            "labels": list(date_counts.keys()),
            "values": list(date_counts.values())
        },
        "top_users": {
            "labels": [u[0] for u in top_users],
            "values": [u[1] for u in top_users]
        }
    })


if __name__ == "__main__":
    app.run(debug=True)
