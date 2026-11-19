import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createHashRouter, RouterProvider } from "react-router-dom";
import { Provider } from "./store";
import { App } from "./App";
import { ToastProvider } from "./Feedback";
import { InputHardwareProvider } from "./InputHardware";
import "./tokens.css";
import "./style.css";
import "./ux.css";
import "./room-scenes.css";
import "./record-inputs.css";
import "./input-controls.css";
import { SharedShowtime } from "./SharedShowtime";
import { initializeAppearance } from "./Appearance";
import "./appearance.css";
initializeAppearance();
const router = createHashRouter([{ path: "*", element: (
  <Provider><InputHardwareProvider><App /></InputHardwareProvider></Provider>
) }]);
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ToastProvider>
      {location.pathname === "/showtime" ? <SharedShowtime /> : <RouterProvider router={router} />}
    </ToastProvider>
  </StrictMode>,
);
