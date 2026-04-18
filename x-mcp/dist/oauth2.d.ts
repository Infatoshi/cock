export declare class OAuth2Manager {
    private tokens;
    private clientId;
    private clientSecret;
    constructor(clientId: string, clientSecret: string);
    private loadTokens;
    private saveTokens;
    get isAuthorized(): boolean;
    getAccessToken(): Promise<string>;
    private refreshAccessToken;
    /**
     * Starts the OAuth 2.0 PKCE authorization flow.
     * Opens a local HTTP server, returns the URL the user must visit.
     * Resolves when the callback is received and tokens are stored.
     */
    authorize(): Promise<string>;
}
//# sourceMappingURL=oauth2.d.ts.map