import time
from bisect import bisect_left

import matching
import queries

TOP_N = 12                  # how many places to show
MAX_PER_BUCKET = 3          # at most this many from one bucket
MIN_NEIGHBOR_REVIEWS = 2    # a place needs >= 2 neighbors who reviewed it
NEIGHBOR_WEIGHT = 0.6       # blend when >= 2 neighbors rated the place
TASTE_WEIGHT = 0.4          
MATCH_WEIGHT = 0.6          # inside the taste score: bucket match vs the place's own rating
RATING_WEIGHT = 0.4
PRIOR_STARS = 3.5           # a place with very few reviews is pulled toward this rating,
PRIOR_WEIGHT = 10           # so a 5.0 from 2 reviews doesn't beat a 4.6 from 400 reviews
FOCUS_BOOST = 0.15          # place is in one of the board's focus buckets
VIBE_BOOST = 0.15           # max boost for famous / hidden gem
GEM_MIN_STARS = 4.0         # a "hidden gem" must have good stars
POOL_SECONDS = 24*3600      # cache a city's places for 1 day (same idea as matching.py)
REC_SECONDS = 300           # reuse a board's recommendations for 5 minutes

### Friendly names for reasons (same labels as BUCKET_LABELS in app.py)
BUCKET_NAMES = {
    "food": "food & drink", "nightlife": "nightlife", "culture": "arts & culture",
    "outdoors": "the outdoors", "experiences": "fun & attractions",
    "relaxation": "relaxing & unwinding", "shopping": "shopping", "stays": "great places to stay",
}

_pool_cache = {}   # {city: {"time", "places", "buckets", "counts"}}
_rec_cache = {} # {(user_id, board_id): (time, results)}

def clear_recommendations(user_id=None, board_id=None):
    """Forget saved recommendations after preferences or a trip vibe change."""
    print("CLEARING recommendations for user", user_id, "board", board_id)
    for key in list(_rec_cache):
        if (user_id is None or key[0] == user_id) and (board_id is None or key[1] == board_id):
            del _rec_cache[key]

def _city_pool(city):
    hit = _pool_cache.get(city)
    if hit and time.time() - hit["time"] < POOL_SECONDS:
        return hit

    buckets = {}
    for row in queries.select_place_buckets(city):
        buckets.setdefault(row["business_id"], {}).setdefault(row["bucket"], row["category"])
    places = [p for p in queries.select_places(city, "", 100000)
              if p["business_id"] in buckets and p["stars"] is not None]
    counts = sorted(p["review_count"] or 0 for p in places)

    pool = {"time": time.time(), "places": places, "buckets": buckets, "counts": counts}
    _pool_cache[city] = pool
    return pool


def score_from_neighbors(city, neighbors):
    similarity = dict(neighbors)                      # {yelp_user_id: similarity}
    totals = {}                                       # business_id -> [sum(sim*stars), sum(sim), n]
    for row in queries.select_neighbor_reviews(city, list(similarity)):
        weight = similarity.get(row["user_id"], 0)    # .get: safe if MySQL matched an ID with different case
        if weight <= 0:
            continue
        t = totals.setdefault(row["business_id"], [0.0, 0.0, 0])
        t[0] += weight * float(row["stars"])          ### weight each rating by that neighbor's similarity
        t[1] += weight
        t[2] += 1

    scores = {}
    for business_id, (weighted_sum, weight_sum, n) in totals.items():
        if n < MIN_NEIGHBOR_REVIEWS:
            continue
        average = weighted_sum / weight_sum           # similarity-weighted average, 1..5 stars
        scores[business_id] = {"score": (average - 1) / 4,   ### 1..5 stars -> 0..1
                               "count": n, "avg": average}
    return scores


def neighbor_affinity(neighbors):
    similarity = dict(neighbors)
    total = sum(similarity.values())
    affinity = {}
    if total <= 0:
        return affinity
    for row in queries.select_shadow_likes(list(similarity)):
        affinity[row["bucket"]] = affinity.get(row["bucket"], 0) + similarity.get(row["yelp_user_id"], 0)
    return {bucket: min(value / total, 1.0) for bucket, value in affinity.items()}

def rating_score(stars, review_count):
    n = review_count or 0
    adjusted = (float(stars) * n + PRIOR_STARS * PRIOR_WEIGHT) / (n + PRIOR_WEIGHT)
    return (adjusted - 1) / 4

def taste_score(place_buckets, likes, affinity, stars, review_count):
    match = max((0.5 * (b in likes) + 0.5 * affinity.get(b, 0) for b in place_buckets), default=0)
    return MATCH_WEIGHT * match + RATING_WEIGHT * rating_score(stars, review_count)

def vibe_boost(place_buckets, stars, pop, vibe):
    boost, tags = 0.0, []
    if place_buckets & set(vibe["focus"]):
        boost += FOCUS_BOOST                                   ### focus buckets get a boost
        tags.append("fits this trip's focus")
    if vibe["vibe"] == "famous":
        boost += VIBE_BOOST * pop                              ### many reviews = more boost
        if pop >= 0.75:
            tags.append("one of the most-reviewed spots here")
    elif vibe["vibe"] == "hidden" and float(stars) >= GEM_MIN_STARS:
        boost += VIBE_BOOST * (1 - pop)                        ### few reviews + good stars = more boost
        if pop <= 0.4:
            tags.append("a hidden gem")
    ### "mix" adds no popularity boost: both kinds compete on score alone
    return boost, tags

def make_reason(city, place, primary, category, neighbor, likes, affinity, tags):
    stars = float(place["stars"])
    if neighbor:
        main = f"{neighbor['count']} travelers with tastes like yours rated this {neighbor['avg']:.1f} stars"
    elif stars >= 4.5:
        main = f"Top-rated {category.lower()} in {city}"
    elif primary in likes:
        main = f"Matches your interest in {BUCKET_NAMES[primary]}"
    elif affinity.get(primary, 0) > 0:
        main = f"Popular with travelers like you who love {BUCKET_NAMES[primary]}"
    else:
        main = f"Well-rated {category.lower()} in {city}"
    return main + ("; " + ", ".join(tags) if tags else "")


def pick_top(ranked):
    chosen, used, per_bucket = [], set(), {}

    # 1) best places first, at most MAX_PER_BUCKET from one category (keeps the list varied)
    for item in ranked:                                   # ranked is best-first
        if len(chosen) == TOP_N:
            break
        if per_bucket.get(item["primary"], 0) >= MAX_PER_BUCKET:
            continue
        chosen.append(item)
        used.add(item["business_id"])
        per_bucket[item["primary"]] = per_bucket.get(item["primary"], 0) + 1

    # 2) still short (most places fall in 1-2 categories): fill the rest by score, no category limit
    for item in ranked:
        if len(chosen) == TOP_N:
            break
        if item["business_id"] not in used:
            chosen.append(item)
            used.add(item["business_id"])

    chosen.sort(key=lambda p: (-p["rec_score"], p["name"]))
    return chosen

def get_recommendations(user_id, board):
    # Same user + board within 5 minutes: reuse the last results (adding a place doesn't change them)
    key = (user_id, board["board_id"])
    hit = _rec_cache.get(key)
    if hit and time.time() - hit[0] < REC_SECONDS:
        return hit[1]

    city = board["destination"]
    vibe = queries.select_trip_vibe(board["board_id"])    # None -> skip the vibe step

    neighbors = matching.get_neighbors(user_id, city)
    if not neighbors:
        return None

    _answers, feelings, _free_text = queries.select_user_onboarding(user_id)
    likes = {b for b, f in feelings.items() if f == "like"}
    dislikes = {b for b, f in feelings.items() if f == "dislike"}

    pool = _city_pool(city)
    neighbor_scores = score_from_neighbors(city, neighbors)      # task 5
    affinity = neighbor_affinity(neighbors)                      # for task 6
    counts = pool["counts"]

    ranked = []
    for place in pool["places"]:
        business_id = place["business_id"]
        by_bucket = pool["buckets"][business_id]                 # {bucket: category name}
        place_buckets = set(by_bucket)

        if place_buckets & dislikes:
            continue

        taste = taste_score(place_buckets, likes, affinity, place["stars"], place["review_count"])
        neighbor = neighbor_scores.get(business_id)              # None if < 2 neighbors rated it
        if neighbor:
            score = NEIGHBOR_WEIGHT * neighbor["score"] + TASTE_WEIGHT * taste
        else:
            score = taste

        tags = []
        if vibe:
            pop = min(bisect_left(counts, place["review_count"] or 0) / max(len(counts) - 1, 1), 1.0)
            boost, tags = vibe_boost(place_buckets, place["stars"], pop, vibe)
            score += boost

        primary = max(sorted(place_buckets), key=lambda b: (b in likes, affinity.get(b, 0)))

        reason = make_reason(city, place, primary, by_bucket[primary], neighbor, likes, affinity, tags)

        item = dict(place)               # copy: the pool is cached and shared between requests
        item["reason"] = reason
        item["rec_score"] = round(score, 4)
        item["primary"] = primary
        ranked.append(item)

    ranked.sort(key=lambda p: (-p["rec_score"], p["name"]))
    result = pick_top(ranked)
    _rec_cache[key] = (time.time(), result)
    return result

