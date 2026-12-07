// Shared settings for orderblock.html and kite-login.html.
// Everything here is PUBLIC by design (Firebase web config, Kite api_key).
// Secrets (Kite API secret, writer password) live only in .env.kite on the server.
window.OB_CONFIG = {
  firebase: {
    apiKey: 'AIzaSyC2UpwCw_E1eOK0WI1uqkMRXfHQWkffoTA',
    authDomain: 'dropout-terminal.firebaseapp.com',
    databaseURL: 'https://dropout-terminal-default-rtdb.asia-southeast1.firebasedatabase.app',
    projectId: 'dropout-terminal',
    appId: '1:739218204612:web:1bbecd732fae6bfba7e691'
  },
  // Google e-mails that can approve members and do the daily Kite login
  adminEmails: ['dinankarparmar12345@gmail.com'],
  // Kite Connect app api_key (public). Redirect URL in the Kite app must be
  // https://dropouttraders.in/kite-login.html
  kiteApiKey: 'odbfo9wym6za2d5t'
};
