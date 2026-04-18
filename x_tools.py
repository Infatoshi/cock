"""X (Twitter) API read tools for the Discord bot.

Uses bearer token auth for read-only operations:
- Fetch individual tweets
- Search recent tweets
- Look up user profiles
- Get user timelines
"""

import os
import re
import json
import logging
import urllib.request
import urllib.parse
import urllib.error

logger = logging.getLogger(__name__)

API_BASE = "https://api.x.com/2"


def _bearer_get(endpoint, params=None):
    """Make a bearer-token authenticated GET request to the X API."""
    bearer = os.getenv("X_BEARER_TOKEN")
    if not bearer:
        return {"error": "X_BEARER_TOKEN not configured"}

    url = f"{API_BASE}/{endpoint}"
    if params:
        url += "?" + urllib.parse.urlencode(params)

    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {bearer}",
        "User-Agent": "cock-discord-bot/1.0",
    })

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode() if e.fp else ""
        return {"error": f"HTTP {e.code}: {body[:500]}"}
    except Exception as e:
        return {"error": str(e)}


def _parse_tweet_id(input_str):
    """Extract tweet ID from a URL or raw ID string."""
    match = re.search(r'(?:twitter\.com|x\.com)/\w+/status/(\d+)', input_str)
    if match:
        return match.group(1)
    stripped = input_str.strip()
    if re.match(r'^\d+$', stripped):
        return stripped
    return None


def get_tweet(tweet_id):
    """Fetch a tweet by ID or URL. Returns tweet text, author, metrics."""
    tid = _parse_tweet_id(tweet_id)
    if not tid:
        return {"error": f"Invalid tweet ID or URL: {tweet_id}"}

    data = _bearer_get(f"tweets/{tid}", {
        "tweet.fields": "created_at,public_metrics,author_id,conversation_id,referenced_tweets,entities,lang,note_tweet",
        "expansions": "author_id,referenced_tweets.id",
        "user.fields": "name,username,verified,public_metrics",
    })

    # Flatten into a more readable format for the LLM
    if "data" in data and "includes" in data:
        tweet = data["data"]
        users = {u["id"]: u for u in data.get("includes", {}).get("users", [])}
        author = users.get(tweet.get("author_id"), {})
        return {
            "text": tweet.get("note_tweet", {}).get("text") or tweet.get("text", ""),
            "author": f"@{author.get('username', '?')} ({author.get('name', '?')})",
            "created_at": tweet.get("created_at", ""),
            "metrics": tweet.get("public_metrics", {}),
            "id": tweet.get("id"),
        }
    return data


def search_tweets(query, max_results=10):
    """Search recent tweets (last 7 days)."""
    max_results = max(10, min(int(max_results), 100))
    data = _bearer_get("tweets/search/recent", {
        "query": query,
        "max_results": str(max_results),
        "tweet.fields": "created_at,public_metrics,author_id,entities,lang,note_tweet",
        "expansions": "author_id",
        "user.fields": "name,username,verified",
    })

    # Flatten results for readability
    if "data" in data:
        users = {u["id"]: u for u in data.get("includes", {}).get("users", [])}
        results = []
        for tweet in data["data"]:
            author = users.get(tweet.get("author_id"), {})
            results.append({
                "text": tweet.get("note_tweet", {}).get("text") or tweet.get("text", ""),
                "author": f"@{author.get('username', '?')} ({author.get('name', '?')})",
                "created_at": tweet.get("created_at", ""),
                "metrics": tweet.get("public_metrics", {}),
                "id": tweet.get("id"),
            })
        return {"tweets": results, "count": len(results)}
    return data


def get_user(username):
    """Look up a user profile by username."""
    username = username.lstrip("@").strip()
    data = _bearer_get(f"users/by/username/{username}", {
        "user.fields": "created_at,description,public_metrics,verified,profile_image_url,location",
    })

    if "data" in data:
        u = data["data"]
        return {
            "username": f"@{u.get('username', '')}",
            "name": u.get("name", ""),
            "bio": u.get("description", ""),
            "location": u.get("location", ""),
            "verified": u.get("verified", False),
            "metrics": u.get("public_metrics", {}),
            "id": u.get("id"),
            "created_at": u.get("created_at", ""),
        }
    return data


def get_user_tweets(username, max_results=10):
    """Get recent tweets from a user by username."""
    user_data = get_user(username)
    if "error" in user_data:
        return user_data
    if "id" not in user_data:
        return {"error": f"Could not find user: {username}"}

    user_id = user_data["id"]
    max_results = max(5, min(int(max_results), 100))

    data = _bearer_get(f"users/{user_id}/tweets", {
        "max_results": str(max_results),
        "tweet.fields": "created_at,public_metrics,author_id,entities,lang,note_tweet",
        "expansions": "author_id,referenced_tweets.id",
        "user.fields": "name,username,verified",
    })

    if "data" in data:
        results = []
        for tweet in data["data"]:
            results.append({
                "text": tweet.get("note_tweet", {}).get("text") or tweet.get("text", ""),
                "created_at": tweet.get("created_at", ""),
                "metrics": tweet.get("public_metrics", {}),
                "id": tweet.get("id"),
            })
        return {
            "user": f"@{username}",
            "tweets": results,
            "count": len(results),
        }
    return data


# Tool execution dispatcher
def execute_x_tool(tool_name, args):
    """Execute an X tool by name. Returns JSON string."""
    try:
        if tool_name == "get_tweet":
            result = get_tweet(args.get("tweet_id", ""))
        elif tool_name == "search_x":
            result = search_tweets(args.get("query", ""), args.get("max_results", 10))
        elif tool_name == "get_x_user":
            result = get_user(args.get("username", ""))
        elif tool_name == "get_x_user_tweets":
            result = get_user_tweets(args.get("username", ""), args.get("max_results", 10))
        else:
            return None  # not an X tool
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"X tool error ({tool_name}): {e}")
        return json.dumps({"error": str(e)})
