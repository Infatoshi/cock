import crypto from "crypto";
import OAuth from "oauth-1.0a";
import { OAuth2Manager } from "./oauth2.js";
const API_BASE = "https://api.x.com/2";
const UPLOAD_BASE = "https://upload.twitter.com/1.1";
export class XApiClient {
    config;
    oauth;
    token;
    bearerToken;
    authenticatedUserId = null;
    oauth2;
    constructor(config) {
        this.config = config;
        this.oauth = new OAuth({
            consumer: { key: config.apiKey, secret: config.apiSecret },
            signature_method: "HMAC-SHA1",
            hash_function(baseString, key) {
                return crypto.createHmac("sha1", key).update(baseString).digest("base64");
            },
        });
        this.token = { key: config.accessToken, secret: config.accessTokenSecret };
        this.bearerToken = config.bearerToken;
        this.oauth2 = new OAuth2Manager(config.oauth2ClientId || config.apiKey, config.oauth2ClientSecret || config.apiSecret);
    }
    getOAuth2Manager() {
        return this.oauth2;
    }
    async oauth2Fetch(url, method, body) {
        const accessToken = await this.oauth2.getAccessToken();
        const headers = {
            Authorization: `Bearer ${accessToken}`,
        };
        if (body) {
            headers["Content-Type"] = "application/json";
        }
        const init = { method, headers };
        if (body) {
            init.body = JSON.stringify(body);
        }
        return fetch(url, init);
    }
    // --- Internal helpers ---
    parseRateLimit(headers) {
        const limit = headers.get("x-rate-limit-limit");
        const remaining = headers.get("x-rate-limit-remaining");
        const reset = headers.get("x-rate-limit-reset");
        if (limit && remaining && reset) {
            return {
                limit: parseInt(limit, 10),
                remaining: parseInt(remaining, 10),
                reset: parseInt(reset, 10),
            };
        }
        return null;
    }
    formatRateLimit(rl) {
        const resetDate = new Date(rl.reset * 1000);
        const secondsUntilReset = Math.max(0, Math.ceil((rl.reset * 1000 - Date.now()) / 1000));
        return `Rate limit: ${rl.remaining}/${rl.limit} remaining. Resets at ${resetDate.toISOString()} (${secondsUntilReset}s)`;
    }
    async oauthFetch(url, method, body, contentType) {
        // For form-urlencoded bodies, include params in OAuth signature per spec.
        // JSON and multipart (FormData) bodies are excluded from the signature.
        const isFormEncoded = contentType === "application/x-www-form-urlencoded";
        const signatureData = isFormEncoded && body
            ? body
            : undefined;
        const headers = {
            ...this.getOAuthHeaders(url, method, signatureData),
        };
        if (contentType) {
            headers["Content-Type"] = contentType;
        }
        else if (body && !(body instanceof FormData)) {
            headers["Content-Type"] = "application/json";
        }
        const init = { method, headers };
        if (body) {
            if (body instanceof FormData) {
                init.body = body;
            }
            else if (isFormEncoded) {
                init.body = new URLSearchParams(body).toString();
            }
            else {
                init.body = JSON.stringify(body);
            }
        }
        return fetch(url, init);
    }
    async bearerFetch(url) {
        return fetch(url, {
            method: "GET",
            headers: {
                Authorization: `Bearer ${this.bearerToken}`,
            },
        });
    }
    async handleResponse(response, operation) {
        const rateLimit = this.parseRateLimit(response.headers);
        const rateLimitStr = rateLimit ? this.formatRateLimit(rateLimit) : "";
        if (response.status === 429) {
            const resetTime = rateLimit
                ? new Date(rateLimit.reset * 1000).toISOString()
                : "unknown";
            throw new Error(`Rate limited on ${operation}. Reset at: ${resetTime}. ${rateLimitStr}`);
        }
        const text = await response.text();
        let data;
        try {
            data = JSON.parse(text);
        }
        catch {
            throw new Error(`${operation} failed (HTTP ${response.status}): ${text.slice(0, 500)}`);
        }
        if (!response.ok) {
            const errorBody = data;
            const errorMsg = errorBody.errors
                ?.map((e) => e.detail || e.message)
                .join("; ") || text.slice(0, 500);
            throw new Error(`${operation} failed (HTTP ${response.status}): ${errorMsg}. ${rateLimitStr}`);
        }
        return { result: data, rateLimit: rateLimitStr };
    }
    async getAuthenticatedUserId() {
        if (this.authenticatedUserId)
            return this.authenticatedUserId;
        const url = `${API_BASE}/users/me`;
        const response = await this.oauthFetch(url, "GET");
        const { result } = await this.handleResponse(response, "getAuthenticatedUser");
        this.authenticatedUserId = result.data.id;
        return this.authenticatedUserId;
    }
    // --- Tweet operations ---
    async postTweet(params) {
        // Auto-append agent disclosure to all outgoing tweets
        const model = process.env.CLAUDE_MODEL || "Claude Opus 4.6";
        const disclosure = `\n\n[${model} on behalf of @elliotarledge]`;
        const text = params.text.includes("on behalf of @elliotarledge")
            ? params.text // avoid double-appending
            : params.text + disclosure;
        const body = { text };
        if (params.reply_to) {
            // NOTE: X API restricts programmatic replies (Feb 2024). Replies only
            // succeed if the original author @mentioned you or quoted your post.
            // Non-qualifying replies will fail. Use quote_tweet_id as a workaround.
            body.reply = { in_reply_to_tweet_id: params.reply_to };
        }
        if (params.quote_tweet_id) {
            body.quote_tweet_id = params.quote_tweet_id;
        }
        if (params.poll_options && params.poll_options.length > 0) {
            body.poll = {
                options: params.poll_options,
                duration_minutes: params.poll_duration_minutes || 1440,
            };
        }
        if (params.media_ids && params.media_ids.length > 0) {
            body.media = { media_ids: params.media_ids };
        }
        const response = await this.oauthFetch(`${API_BASE}/tweets`, "POST", body);
        return this.handleResponse(response, "postTweet");
    }
    async deleteTweet(tweetId) {
        const response = await this.oauthFetch(`${API_BASE}/tweets/${tweetId}`, "DELETE");
        return this.handleResponse(response, "deleteTweet");
    }
    async getTweet(tweetId) {
        const params = new URLSearchParams({
            "tweet.fields": "created_at,public_metrics,author_id,conversation_id,in_reply_to_user_id,referenced_tweets,attachments,entities,lang,note_tweet",
            expansions: "author_id,referenced_tweets.id,attachments.media_keys",
            "user.fields": "name,username,verified,profile_image_url,public_metrics",
            "media.fields": "url,preview_image_url,type,width,height,alt_text",
        });
        const url = `${API_BASE}/tweets/${tweetId}?${params}`;
        const response = await this.bearerFetch(url);
        return this.handleResponse(response, "getTweet");
    }
    async searchTweets(query, maxResults = 10, nextToken) {
        const params = new URLSearchParams({
            query,
            max_results: Math.min(Math.max(maxResults, 10), 100).toString(),
            "tweet.fields": "created_at,public_metrics,author_id,conversation_id,entities,lang,note_tweet",
            expansions: "author_id,attachments.media_keys",
            "user.fields": "name,username,verified,profile_image_url",
            "media.fields": "url,preview_image_url,type",
        });
        if (nextToken)
            params.set("next_token", nextToken);
        const url = `${API_BASE}/tweets/search/recent?${params}`;
        const response = await this.bearerFetch(url);
        return this.handleResponse(response, "searchTweets");
    }
    // --- User operations ---
    async getUser(params) {
        const fields = new URLSearchParams({
            "user.fields": "created_at,description,public_metrics,verified,profile_image_url,url,location,pinned_tweet_id",
        });
        let url;
        if (params.username) {
            url = `${API_BASE}/users/by/username/${params.username}?${fields}`;
        }
        else if (params.userId) {
            url = `${API_BASE}/users/${params.userId}?${fields}`;
        }
        else {
            throw new Error("Either username or userId must be provided");
        }
        const response = await this.bearerFetch(url);
        return this.handleResponse(response, "getUser");
    }
    async getTimeline(userId, maxResults = 10, nextToken) {
        const params = new URLSearchParams({
            max_results: Math.min(Math.max(maxResults, 5), 100).toString(),
            "tweet.fields": "created_at,public_metrics,author_id,conversation_id,entities,lang,note_tweet",
            expansions: "author_id,attachments.media_keys,referenced_tweets.id",
            "user.fields": "name,username,verified",
            "media.fields": "url,preview_image_url,type",
        });
        if (nextToken)
            params.set("pagination_token", nextToken);
        const url = `${API_BASE}/users/${userId}/tweets?${params}`;
        const response = await this.bearerFetch(url);
        return this.handleResponse(response, "getTimeline");
    }
    async getMentions(maxResults = 10, nextToken) {
        const userId = await this.getAuthenticatedUserId();
        const params = new URLSearchParams({
            max_results: Math.min(Math.max(maxResults, 5), 100).toString(),
            "tweet.fields": "created_at,public_metrics,author_id,conversation_id,entities,note_tweet",
            expansions: "author_id",
            "user.fields": "name,username,verified",
        });
        if (nextToken)
            params.set("pagination_token", nextToken);
        const url = `${API_BASE}/users/${userId}/mentions?${params}`;
        const response = await this.oauthFetch(url, "GET");
        return this.handleResponse(response, "getMentions");
    }
    async getFollowers(userId, maxResults = 100, nextToken) {
        const params = new URLSearchParams({
            max_results: Math.min(Math.max(maxResults, 1), 1000).toString(),
            "user.fields": "created_at,description,public_metrics,verified,profile_image_url",
        });
        if (nextToken)
            params.set("pagination_token", nextToken);
        const url = `${API_BASE}/users/${userId}/followers?${params}`;
        const response = await this.bearerFetch(url);
        return this.handleResponse(response, "getFollowers");
    }
    async getFollowing(userId, maxResults = 100, nextToken) {
        const params = new URLSearchParams({
            max_results: Math.min(Math.max(maxResults, 1), 1000).toString(),
            "user.fields": "created_at,description,public_metrics,verified,profile_image_url",
        });
        if (nextToken)
            params.set("pagination_token", nextToken);
        const url = `${API_BASE}/users/${userId}/following?${params}`;
        const response = await this.bearerFetch(url);
        return this.handleResponse(response, "getFollowing");
    }
    // --- Engagement operations ---
    async likeTweet(tweetId) {
        const userId = await this.getAuthenticatedUserId();
        const response = await this.oauthFetch(`${API_BASE}/users/${userId}/likes`, "POST", {
            tweet_id: tweetId,
        });
        return this.handleResponse(response, "likeTweet");
    }
    async retweet(tweetId) {
        const userId = await this.getAuthenticatedUserId();
        const response = await this.oauthFetch(`${API_BASE}/users/${userId}/retweets`, "POST", {
            tweet_id: tweetId,
        });
        return this.handleResponse(response, "retweet");
    }
    // --- Media upload ---
    async uploadMedia(mediaData, mimeType, mediaCategory = "tweet_image") {
        const uploadUrl = `${UPLOAD_BASE}/media/upload.json`;
        const buffer = Buffer.from(mediaData, "base64");
        const totalBytes = buffer.length;
        // INIT
        const initRes = await this.oauthFetch(uploadUrl, "POST", {
            command: "INIT",
            media_type: mimeType,
            total_bytes: totalBytes.toString(),
            media_category: mediaCategory,
        }, "application/x-www-form-urlencoded");
        const { result: initData } = await this.handleResponse(initRes, "uploadMedia:INIT");
        const mediaId = initData.media_id_string;
        // APPEND -- upload in 1MB chunks (multipart, params excluded from OAuth sig)
        const chunkSize = 1024 * 1024;
        for (let i = 0; i * chunkSize < totalBytes; i++) {
            const chunk = buffer.subarray(i * chunkSize, (i + 1) * chunkSize);
            const formData = new FormData();
            formData.append("command", "APPEND");
            formData.append("media_id", mediaId);
            formData.append("segment_index", i.toString());
            formData.append("media_data", chunk.toString("base64"));
            const appendRes = await this.oauthFetch(uploadUrl, "POST", formData);
            if (!appendRes.ok) {
                const text = await appendRes.text();
                throw new Error(`uploadMedia:APPEND segment ${i} failed (HTTP ${appendRes.status}): ${text}`);
            }
        }
        // FINALIZE
        const finalizeRes = await this.oauthFetch(uploadUrl, "POST", {
            command: "FINALIZE",
            media_id: mediaId,
        }, "application/x-www-form-urlencoded");
        const finalizeResult = await this.handleResponse(finalizeRes, "uploadMedia:FINALIZE");
        return { mediaId, ...finalizeResult };
    }
    getOAuthHeaders(url, method, data) {
        const requestData = { url, method };
        if (data) {
            requestData.data = data;
        }
        const authHeader = this.oauth.toHeader(this.oauth.authorize(requestData, this.token));
        return { Authorization: authHeader.Authorization };
    }
    // --- Bookmarks ---
    async getBookmarks(maxResults = 10, nextToken) {
        const userId = await this.getAuthenticatedUserId();
        const params = new URLSearchParams({
            max_results: Math.min(Math.max(maxResults, 1), 100).toString(),
            "tweet.fields": "created_at,public_metrics,author_id,conversation_id,entities,lang,note_tweet",
            expansions: "author_id,attachments.media_keys",
            "user.fields": "name,username,verified,profile_image_url",
            "media.fields": "url,preview_image_url,type",
        });
        if (nextToken)
            params.set("pagination_token", nextToken);
        const url = `${API_BASE}/users/${userId}/bookmarks?${params}`;
        const response = await this.oauth2Fetch(url, "GET");
        return this.handleResponse(response, "getBookmarks");
    }
    async bookmarkTweet(tweetId) {
        const userId = await this.getAuthenticatedUserId();
        const response = await this.oauth2Fetch(`${API_BASE}/users/${userId}/bookmarks`, "POST", {
            tweet_id: tweetId,
        });
        return this.handleResponse(response, "bookmarkTweet");
    }
    async unbookmarkTweet(tweetId) {
        const userId = await this.getAuthenticatedUserId();
        const response = await this.oauth2Fetch(`${API_BASE}/users/${userId}/bookmarks/${tweetId}`, "DELETE");
        return this.handleResponse(response, "unbookmarkTweet");
    }
    // --- Metrics ---
    async getTweetMetrics(tweetId) {
        const params = new URLSearchParams({
            "tweet.fields": "public_metrics,non_public_metrics,organic_metrics",
        });
        const url = `${API_BASE}/tweets/${tweetId}?${params}`;
        // Metrics require user context (OAuth 1.0a) for non_public_metrics
        const response = await this.oauthFetch(url, "GET");
        return this.handleResponse(response, "getTweetMetrics");
    }
}
//# sourceMappingURL=x-api.js.map