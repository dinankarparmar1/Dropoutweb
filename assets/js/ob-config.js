// Shared settings for orderblock.html and kite-login.html.
// Everything here is PUBLIC by design (Firebase web config, Kite api_key).
// Secrets (Kite API secret, writer password) live only in .env.kite on the server.
window.OB_CONFIG = {
  firebase: { apiKey: '', authDomain: '', databaseURL: '', projectId: '', appId: '' },
  // Google e-mails that can approve members and do the daily Kite login
  adminEmails: [],
  // Kite Connect app api_key (public). Redirect URL in the Kite app must be
  // https://dropouttraders.in/kite-login.html
  kiteApiKey: ''
};
