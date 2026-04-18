import { OAuth2Manager } from "./oauth2.js";
export interface XApiConfig {
    apiKey: string;
    apiSecret: string;
    accessToken: string;
    accessTokenSecret: string;
    bearerToken: string;
    oauth2ClientId?: string;
    oauth2ClientSecret?: string;
}
export declare class XApiClient {
    private config;
    private oauth;
    private token;
    private bearerToken;
    private authenticatedUserId;
    private oauth2;
    constructor(config: XApiConfig);
    getOAuth2Manager(): OAuth2Manager;
    private oauth2Fetch;
    private parseRateLimit;
    private formatRateLimit;
    private oauthFetch;
    private bearerFetch;
    private handleResponse;
    getAuthenticatedUserId(): Promise<string>;
    postTweet(params: {
        text: string;
        reply_to?: string;
        quote_tweet_id?: string;
        poll_options?: string[];
        poll_duration_minutes?: number;
        media_ids?: string[];
    }): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    deleteTweet(tweetId: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    getTweet(tweetId: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    searchTweets(query: string, maxResults?: number, nextToken?: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    getUser(params: {
        username?: string;
        userId?: string;
    }): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    getTimeline(userId: string, maxResults?: number, nextToken?: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    getMentions(maxResults?: number, nextToken?: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    getFollowers(userId: string, maxResults?: number, nextToken?: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    getFollowing(userId: string, maxResults?: number, nextToken?: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    likeTweet(tweetId: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    retweet(tweetId: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    uploadMedia(mediaData: string, mimeType: string, mediaCategory?: string): Promise<{
        result: unknown;
        rateLimit: string;
        mediaId: string;
    }>;
    private getOAuthHeaders;
    getBookmarks(maxResults?: number, nextToken?: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    bookmarkTweet(tweetId: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    unbookmarkTweet(tweetId: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
    getTweetMetrics(tweetId: string): Promise<{
        result: unknown;
        rateLimit: string;
    }>;
}
//# sourceMappingURL=x-api.d.ts.map