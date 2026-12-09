async function restoreSessionIfNeeded() {
  if (STATE.authenticated || !sessionToken) return;
  try {
    const res = await fetch('/api/v1/bootstrap', { headers: authHeaders() });
    if (!res.ok) return;
    const data = await res.json();
    if (data.authenticated) {
      applyBootstrap(data);
    } else {
      sessionToken = '';
      localStorage.removeItem('mcte_cv_token');
    }
  } catch (_) {}
}

renderRollEditor('up');
applyBootstrap(STATE);
restoreSessionIfNeeded();
