import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { HashRouter } from "react-router-dom";
import { Provider } from "./store";
import { App } from "./App";
import { InputHardwareProvider } from "./InputHardware";
import "./tokens.css";
import "./style.css";
import "./ux.css";
import "./room-scenes.css";
import "./record-inputs.css";
import "./input-controls.css";
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <HashRouter>
      <Provider>
        <InputHardwareProvider><App /></InputHardwareProvider>
      </Provider>
    </HashRouter>
  </StrictMode>,
);
