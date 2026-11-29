import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';
import './lib/monaco';
import { App } from './App';
import { initBridge } from './lib/bridge';
import { boot, log } from './store';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

initBridge()
  .then(boot)
  .catch((e) => {
    log(`Startup failed: ${e}`, 'error');
    document.getElementById('root')!.textContent = `Wolf Code could not start: ${e}`;
  });

// Uncaught errors go to the Output panel; the count on <body> is read by the UI smoke test.
const countError = (text: string) => {
  log(`UI error: ${text}`, 'error');
  document.body.dataset.uiErrors = String(Number(document.body.dataset.uiErrors || 0) + 1);
  (document.body.dataset.uiErrorText ??= '');
  document.body.dataset.uiErrorText += `${text}\n`;
};
window.addEventListener('error', (e) => countError(e.message));
window.addEventListener('unhandledrejection', (e) => countError(`unhandled rejection: ${e.reason}`));
