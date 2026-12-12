import os
import uuid
from urllib.parse import quote
from flask import Flask, send_from_directory, render_template, flash, redirect, request, session, jsonify
import pymysql
import pymysql.cursors
from queries import (get_db, select_marker_by_location, select_top_markers, get_cities, get_boards_by_user,
                    get_board, create_board, update_board_name, delete_board, set_board_image, 
                    user_on_board, get_marker, get_board_marker_ids, select_places, get_city_categories,
                    add_marker_to_board, get_board_markers, remove_marker_from_board, get_board_members, search_users, add_collaborator,
                    can_view_board, can_edit_board, is_board_owner, select_onboarding_pairs, save_onboarding, select_user_onboarding,
                    save_trip_vibe, select_trip_vibe,
                    remove_collaborator, get_my_vote, cast_vote, clear_vote, get_board_votes,
                    delete_user, get_owned_board_images, verify_password)
from recommend import get_recommendations, clear_recommendations
                    #if we're gonna add invites we also need to make sure create_invite, get_pending_invite, get_invite, and delete_invite are created.

# Onboarding Global Variables
# (bucket, label shown on screen, examples shown under it)
BUCKET_LABELS = [
    ("food", "Food & drink", "Restaurants, cafes, sweets"),
    ("nightlife", "Nightlife", "Bars, breweries, live music"),
    ("culture", "Arts & culture", "Museums, galleries, shows"),
    ("outdoors", "Outdoors", "Parks, hiking, golf"),
    ("experiences", "Fun & attractions", "Theme parks, zoos, escape rooms, tours"),
    ("relaxation", "Relax & unwind", "Spas, massage"),
    ("shopping", "Shopping", "Boutiques, vintage, markets"),
    ("stays", "Where to stay", "Hotels"),
]
BUCKETS = [bucket for bucket, label, examples in BUCKET_LABELS]
VALID_ANSWERS = {"A", "B", "both", "neither"} # used in the pair answering
VIBE_OPTIONS = [
    ("famous", "Famous must-sees", "The spots everyone talks about", "star"),
    ("mix", "A bit of both", "Classics plus a few surprises", "shuffle"),
    ("hidden", "Hidden gems", "Places only locals know", "search"),
]
VALID_VIBES = {option[0] for option in VIBE_OPTIONS}
PAIR_ICONS = {
    "food_quick_vs_sitdown": ("burger", "dinner"),
    "bars_upscale_vs_casual": ("cocktail", "beer"),
    "food_comfort_vs_global": ("drumstick", "globe"),
    "day_spa_vs_adventure": ("relaxation", "mountain"),
    "food_brunch_vs_sweets": ("coffee", "icecream"),
    "night_brewery_vs_music": ("beer", "music"),
    "food_healthy_vs_burger": ("salad", "fries"),
    "shop_fashion_vs_vintage": ("hanger", "vase"),
    "fun_show_vs_games": ("mic", "controller"),
    "day_museum_vs_park": ("culture", "outdoors"),
    "vibe_famous_vs_hidden": ("star", "search"),
}
# Optional photos: static/images/onboarding/<pair_key>_a.jpg and _b.jpg (or .png / .webp)
PAIR_IMAGE_DIR = os.path.join("static", "images", "onboarding")
MAX_LIKES = 4   # favorites on the interest section
MAX_FOCUS = 3   # focus buckets per trip


app = Flask(__name__)
app.secret_key = "wander-session-key"

# Image upload settings
UPLOAD_DIR = os.path.join(app.root_path, "static", "uploads")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB
os.makedirs(UPLOAD_DIR, exist_ok=True)

def require_board(board_id, level="view"):
    if "user_id" not in session:
        return None, redirect("/login")
    board = get_board(board_id)
    check = {"view": can_view_board, "edit": can_edit_board, "owner": is_board_owner}[level]
    # Same message for "missing" and "not allowed" so board IDs aren't leaked
    if board is None or not check(board_id, session["user_id"]):
        flash("Board not found.")
        return None, redirect("/profile")
    return board, None

# Onboarding helpers
def clean_option(text):
    # Drops a leading emoji (e.g. "🍔 Quick bite" -> "Quick bite"), since the page shows icons instead
    if text and not text[0].isalnum() and " " in text:
        return text.split(" ", 1)[1]
    return text

def onboarding_pairs():
    pairs = select_onboarding_pairs()
    for pair in pairs:
        pair["option_a"] = clean_option(pair["option_a"])
        pair["option_b"] = clean_option(pair["option_b"])
    return pairs

def pair_images(pairs):
    # Returns {pair_key: {"A": url, "B": url}} for any photos that exist
    images = {}
    for pair in pairs:
        for side in ("a", "b"):
            for extension in ("jpg", "jpeg", "png", "webp"):
                filename = f"{pair['pair_key']}_{side}.{extension}"
                if os.path.exists(os.path.join(app.root_path, PAIR_IMAGE_DIR, filename)):
                    images.setdefault(pair["pair_key"], {})[side.upper()] = f"/static/images/onboarding/{filename}"
                    break
    return images

def render_onboarding(pairs, answers, interests, free_text, editing, start_step=""):
    return render_template("onboarding.html", pairs=pairs, buckets=BUCKET_LABELS,
                           answers=answers, interests=interests, free_text=free_text or "",
                           editing=editing, max_likes=MAX_LIKES, start_step=start_step,
                           pair_icons=PAIR_ICONS, pair_images=pair_images(pairs))

# Landing page: send people to log in (or to their boards if already logged in)
@app.route("/")
def home():
    if "user_id" in session:
        return redirect("/profile")
    return redirect("/login")

# The course project page (stages, team) that used to be the landing page
@app.route("/about")
def about():
    return send_from_directory(".", "index.html")

@app.route("/project.html")
def project():
    return send_from_directory(".", "project.html")

@app.route("/devplan.html")
def devplan():
    return send_from_directory(".", "devplan.html")

# Stage 3 Additions
@app.route("/signup", methods=["GET", "POST"])
def signup():
    if "user_id" in session:
        return redirect("/profile")

    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip()
        password = request.form["password"]

        if not name or not email or not password:
            flash("Please fill in fields.")
            return render_template("signup.html")
        db = get_db()
        cursor = db.cursor()
        try:
            cursor.execute("INSERT INTO Users (name, email, password) VALUES (%s, %s, %s)", (name, email, password))
            db.commit()
            session["user_id"] = cursor.lastrowid
            session["name"] = name
            return redirect("/onboarding")
        except pymysql.IntegrityError:
            flash("An account already exists.")
        finally:
            cursor.close()
            db.close()

    return render_template("signup.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect("/profile")

    if request.method == "POST":
        email = request.form["email"].strip()
        password = request.form["password"]
        db = get_db()
        cursor = db.cursor()
        cursor.execute("select user_id, name from Users where email = %s and password = %s", (email, password))
        user = cursor.fetchone()
        cursor.close()
        db.close()
        
        if user:
            session["user_id"] = user["user_id"]
            session["name"] = user["name"]
            return redirect("/profile")
        flash("Email or password is wrong")

    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

# Delete user acct 
@app.route("/account/delete", methods=["POST"])
def remove_account():
    if "user_id" not in session:
        return redirect("/login")
    user_id = session["user_id"]

    if not verify_password(user_id, request.form.get("password", "")):
        flash("Wrong password. Your account was not deleted.")
        return redirect("/profile")

    images = get_owned_board_images(user_id)      # grab filenames BEFORE the rows disappear
    if not delete_user(user_id):
        flash("Couldn't delete your account.")
        return redirect("/profile")

    for filename in images:                       # clean up uploaded board photos
        path = os.path.join(UPLOAD_DIR, filename)
        if os.path.exists(path):
            os.remove(path)

    session.clear()                               # log them out
    flash("Your account has been deleted.")
    return redirect("/login")

# Accessed after Login
@app.route("/profile")
def profile():
    if "user_id" not in session:
        return redirect("/login")
    view = request.args.get("view", "all")
    if view not in ("all", "mine", "shared"):
        view = "all"
    my_boards = get_boards_by_user(session["user_id"], view)  
    return render_template("board_profile.html", name=session["name"], boards=my_boards, view=view) 

# Create a new board form
@app.route("/boards/new", methods=["GET", "POST"])
def new_board():
    if "user_id" not in session:
        return redirect("/login")
    if request.method=="POST":
        title = request.form["title"].strip()
        destination = request.form["destination"].strip()

        if not title or not destination:
            flash("Please give your board a title and destination")
            return render_template("board_form.html", cities=get_cities())
        
        board_id = create_board(session["user_id"], title, destination)
        flash(f"Created {title}. Add some places to it.")
        return redirect(f"/boards/{board_id}/places")
    return render_template("board_form.html", cities=get_cities())

# View Board Details: the places saved on this board
@app.route("/boards/<int:board_id>")
def board_details(board_id):
    if "user_id" not in session:
        return redirect("/login")

    board = get_board(board_id)
    if board is None or not user_on_board(board_id, session["user_id"]):
        flash("Board not found.")
        return redirect("/profile")

    markers = get_board_markers(board_id, session["user_id"])
    members = get_board_members(board_id)
    is_owner = (board["creator_id"] == session["user_id"])
    # Voting only makes sense with 2+ people, and only editors (owner/collaborator) can vote
    show_votes = len(members) >= 2 and can_edit_board(board_id, session["user_id"])
    q = request.args.get("q", "").strip()
    user_results = search_users(q, board_id) if (is_owner and q) else []
    return render_template("board_details.html", board=board, markers=markers, members=members,
                           is_owner=is_owner, q=q, user_results=user_results, show_votes=show_votes)

# Vote counts for everyone on the board, as JSON for the page's live updates
def board_votes_json(board_id):
    user_id = session["user_id"]
    member_count = len(get_board_members(board_id))
    places = []
    for row in get_board_votes(board_id, user_id):
        places.append({
            "id": row["business_id"],
            "ups": int(row["ups"]),
            "downs": int(row["downs"]),
            "my_vote": row["my_vote"],
            "everyone_in": member_count >= 2 and int(row["ups"]) == member_count,
        })
    return jsonify(members=member_count,
                   show_votes=member_count >= 2 and can_edit_board(board_id, user_id),
                   places=places)

# The board page asks this every few seconds, so other members' votes show up without reloading
@app.route("/boards/<int:board_id>/votes")
def board_votes(board_id):
    if "user_id" not in session:
        return jsonify(error="login"), 401
    if get_board(board_id) is None or not can_view_board(board_id, session["user_id"]):
        return jsonify(error="not found"), 404
    return board_votes_json(board_id)

# Vote a place up or down. Clicking the same button again takes the vote back.
# The page sends votes with JavaScript (gets JSON back); without JavaScript it's a normal form post.
@app.route("/boards/<int:board_id>/vote/<business_id>", methods=["POST"])
def vote_place(board_id, business_id):
    from_script = request.headers.get("X-Requested-With") == "fetch"
    board, error = require_board(board_id, "edit")
    if error:
        return (jsonify(error="not allowed"), 403) if from_script else error

    try:
        vote = int(request.form.get("vote", ""))
    except ValueError:
        vote = 0
    if vote not in (1, -1):
        if from_script:
            return jsonify(error="invalid vote"), 400
        flash("Invalid vote.")
        return redirect(f"/boards/{board_id}")

    user_id = session["user_id"]
    if get_my_vote(board_id, business_id, user_id) == vote:
        clear_vote(board_id, business_id, user_id)
    elif not cast_vote(board_id, business_id, user_id, vote):
        if from_script:
            return jsonify(error="not on board"), 404
        flash("That place isn't on this board.")

    if from_script:
        return board_votes_json(board_id)
    return redirect(f"/boards/{board_id}#place-{business_id}")

# Add Member to Board
@app.route("/boards/<int:board_id>/members/add", methods=["POST"])
def add_member(board_id):
    if "user_id" not in session:
        return redirect("/login")
    
    board = get_board(board_id)
    if board is None or board["creator_id"] != session["user_id"]:
        flash("Only the owner can add people.")
        return redirect("/profile")
    
    if add_collaborator(board_id, int(request.form["user_id"])):
        flash("Collaborator added.")
    else:
        flash("Person already added, or doesn't exit")
    return redirect(f"/boards/{board_id}")

# Remove Member from Board (owner removes anyone; a collaborator can remove themselves)
@app.route("/boards/<int:board_id>/members/remove", methods=["POST"])
def remove_member(board_id):
    if "user_id" not in session:
        return redirect("/login")

    board = get_board(board_id)
    if board is None or not user_on_board(board_id, session["user_id"]):
        flash("Board not found.")
        return redirect("/profile")

    try:
        target_id = int(request.form["user_id"])
    except (KeyError, ValueError):
        flash("Invalid user.")
        return redirect(f"/boards/{board_id}")

    is_owner = (board["creator_id"] == session["user_id"])
    leaving = (target_id == session["user_id"])
    if not (is_owner or leaving):
        flash("Only the owner can remove people.")
        return redirect(f"/boards/{board_id}")
    if target_id == board["creator_id"]:
        flash("The owner can't be removed from their own board.")
        return redirect(f"/boards/{board_id}")

    if remove_collaborator(board_id, target_id):
        if leaving:
            flash(f"You left {board['title']}.")
            return redirect("/profile")
        flash("Collaborator removed.")
    else:
        flash("That person isn't a collaborator on this board.")
    return redirect(f"/boards/{board_id}")


# Edit Board: change the name and/or image in one save
@app.route("/boards/<int:board_id>/edit", methods=["POST"])
def edit_board(board_id):
    if "user_id" not in session:
        return redirect("/login")

    board = get_board(board_id)
    if board is None:
        flash("Board not found.")
        return redirect("/profile")

    # Name
    new_title = request.form.get("title", "").strip()
    if new_title and new_title != board["title"]:
        if update_board_name(new_title, board_id, session["user_id"]):
            flash(f"Board renamed to {new_title}.")
        else:
            flash("Couldn't rename that board.")

    # Image (optional)
    image = request.files.get("image")
    if image is not None and image.filename != "":
        extension = image.filename.rsplit(".", 1)[-1].lower() if "." in image.filename else ""
        header = image.stream.read(12)
        image.stream.seek(0)
        looks_like_image = (header.startswith(b"\x89PNG")
                            or header.startswith(b"\xff\xd8\xff")
                            or header.startswith(b"GIF8")
                            or (header[:4] == b"RIFF" and header[8:12] == b"WEBP"))
        if extension not in ALLOWED_EXTENSIONS or not looks_like_image:
            flash("Use a PNG, JPG, GIF or WebP image.")
        else:
            filename = uuid.uuid4().hex + "." + extension
            image.save(os.path.join(UPLOAD_DIR, filename))
            if set_board_image(board_id, filename, session["user_id"]):
                flash("Board image updated.")
            else:
                os.remove(os.path.join(UPLOAD_DIR, filename))
                flash("Only the person who created a board can change its image.")

    return redirect("/profile")

# Shown when an image is over 5 MB
@app.errorhandler(413)
def image_too_large(error):
    flash("That image is over 5 MB. Choose a smaller one.")
    return redirect("/profile")

# Delete Board from Page
@app.route("/boards/<int:board_id>/delete", methods=["POST"])
def remove_board(board_id):
    if "user_id" not in session:
        return redirect("/login")
    if delete_board(board_id, session["user_id"]):
        flash("Board deleted.")
    else:
        flash("Couldn't delete board")
    return redirect("/profile")

# Browse places in the board's city so they can be added to the board
@app.route("/boards/<int:board_id>/places")
def browse_places(board_id):
    if "user_id" not in session:
        return redirect("/login")

    board = get_board(board_id)
    if board is None or not user_on_board(board_id, session["user_id"]):
        flash("Board not found.")
        return redirect("/profile")

    category = request.args.get("category", "").strip()
    needs_onboarding = False
    markers = None
    if not category:
        markers = get_recommendations(session["user_id"], board)
        needs_onboarding = markers is None
    if markers is None:
        markers = select_places(board["destination"], category, 50)   # original behavior
    categories = get_city_categories(board["destination"])
    saved_ids = get_board_marker_ids(board_id)
    return render_template("places.html", board=board, markers=markers,
                           saved_ids=saved_ids, category=category, categories=categories,
                           needs_onboarding=needs_onboarding)



    #markers = select_places(board["destination"], category, 50)
    #categories = get_city_categories(board["destination"])
    #saved_ids = get_board_marker_ids(board_id)
    #return render_template("places.html", board=board, markers=markers,
    #                       saved_ids=saved_ids, category=category, categories=categories)

# Add a place to a board
@app.route("/boards/<int:board_id>/add/<business_id>", methods=["POST"])
def add_place(board_id, business_id):
    if "user_id" not in session:
        return redirect("/login")

    board = get_board(board_id)
    if board is None or not user_on_board(board_id, session["user_id"]):
        flash("Board not found.")
        return redirect("/profile")

    category = request.form.get("category", "").strip()
    back = f"/boards/{board_id}/places"
    if category:
        back += "?category=" + quote(category)

    marker = get_marker(business_id)
    if marker is None:
        flash("That place doesn't exist.")
        return redirect(back)

    if add_marker_to_board(board_id, business_id):
        flash(f"Added {marker['name']} to {board['title']}.")
    else:
        flash(f"{marker['name']} is already on {board['title']}.")
    return redirect(back + f"#place-{business_id}")

# Remove a place from a board
@app.route("/boards/<int:board_id>/remove/<business_id>", methods=["POST"])
def remove_place(board_id, business_id):
    if "user_id" not in session:
        return redirect("/login")

    board = get_board(board_id)
    if board is None or not user_on_board(board_id, session["user_id"]):
        flash("Board not found.")
        return redirect("/profile")

    marker = get_marker(business_id)
    if marker is not None and remove_marker_from_board(board_id, business_id):
        flash(f"Removed {marker['name']} from {board['title']}.")
    else:
        flash("That place isn't on this board.")
    return redirect(f"/boards/{board_id}")


# Onboarding: taste questions, shown once after signup and from "Preferences" later
@app.route("/onboarding", methods=["GET", "POST"])
def onboarding():
    if "user_id" not in session:
        return redirect("/login")
    user_id = session["user_id"]
    pairs = onboarding_pairs()

    if request.method == "POST":
        # This-or-that: one radio group per pair, named pair_<pair_key>. Blank means skipped.
        answers = {}
        for pair in pairs:
            answer = request.form.get("pair_" + pair["pair_key"], "")
            if answer in VALID_ANSWERS:
                answers[pair["pair_key"]] = answer

        # Interests: one radio group per bucket, named interest_<bucket>
        interests = {}
        for bucket in BUCKETS:
            feeling = request.form.get("interest_" + bucket, "")
            if feeling in ("like", "dislike"):
                interests[bucket] = feeling
        likes = [b for b in BUCKETS if interests.get(b) == "like"]
        dislikes = [b for b in BUCKETS if interests.get(b) == "dislike"]

        free_text = request.form.get("free_text", "").strip()
        editing = request.form.get("editing") == "1"

        if len(likes) > MAX_LIKES:
            flash(f"Pick up to {MAX_LIKES} favorites.")
            return render_onboarding(pairs, answers, interests, free_text, editing, "step-interests")

        save_onboarding(user_id, free_text or None, answers, likes, dislikes)
        clear_recommendations(user_id=user_id)
        flash("Your travel preferences are saved.")
        return redirect("/profile")

    answers, interests, free_text = select_user_onboarding(user_id)
    editing = bool(answers or interests or free_text)
    return render_onboarding(pairs, answers, interests, free_text, editing)

# Trip vibe: set after a board is created, or changed later from the board page
@app.route("/boards/<int:board_id>/vibe", methods=["GET", "POST"])
def trip_vibe(board_id):
    board, error = require_board(board_id, "edit")
    if error:
        return error

    # After creating a board, continue to adding places; otherwise back to the board
    next_page = request.values.get("next", "")
    done_url = f"/boards/{board_id}/places" if next_page == "places" else f"/boards/{board_id}"

    if request.method == "POST":
        focus = [b for b in request.form.getlist("focus") if b in BUCKETS]
        vibe = request.form.get("vibe", "mix")
        if vibe not in VALID_VIBES:
            vibe = "mix"

        if len(focus) > MAX_FOCUS:
            flash(f"Pick up to {MAX_FOCUS} things this trip is about.")
            return render_template("trip_vibe.html", board=board, buckets=BUCKET_LABELS,
                                   vibe_options=VIBE_OPTIONS, focus=focus, vibe=vibe,
                                   next_page=next_page, done_url=done_url, max_focus=MAX_FOCUS)

        # The city is the board's destination
        save_trip_vibe(board_id, focus, vibe)
        clear_recommendations(board_id=board_id)
        flash("Trip vibe saved.")
        return redirect(done_url)

    saved = select_trip_vibe(board_id)
    if saved:
        focus, vibe = saved["focus"], saved["vibe"]
    else:
        # First time: start with the user's favorite buckets from onboarding
        answers, interests, free_text = select_user_onboarding(session["user_id"])
        focus = [b for b in BUCKETS if interests.get(b) == "like"][:MAX_FOCUS]
        vibe = "mix"

    return render_template("trip_vibe.html", board=board, buckets=BUCKET_LABELS,
                           vibe_options=VIBE_OPTIONS, focus=focus, vibe=vibe,
                           next_page=next_page, done_url=done_url, max_focus=MAX_FOCUS)

def warm_up_recommendations():
    """Do the slow loading once at startup, so the first person to open a board doesn't wait."""
    import time, matching, recommend
    from queries import select_onboarding_pairs
    start = time.time()
    print("Loading recommendation data (this takes a bit)...")
    pair_keys = [row["pair_key"] for row in select_onboarding_pairs()]
    matching._shadow_vectors(pair_keys)              # every shadow profile
    for city in get_cities():
        matching._city_candidates(city)               # reviewers in each city
        recommend._city_pool(city)                    # places in each city
        print("  ready:", city)
    print("Recommendations ready in", round(time.time() - start, 1), "seconds")

if __name__ == "__main__":
    # With debug=True Flask starts the app twice; only warm up in the copy that serves pages
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        warm_up_recommendations()
    app.run(host="0.0.0.0", port=5027, debug=True)
