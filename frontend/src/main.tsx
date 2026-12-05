import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App.tsx";
import "./index.css";
import { applyTheme, useSettings } from "./store/settings";

applyTheme(useSettings.getState().theme); // before first paint: no light flash in dark mode

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
