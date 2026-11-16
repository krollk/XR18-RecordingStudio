import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createHashRouter, RouterProvider } from "react-router-dom";
import { Provider } from "./store";
import { App } from "./App";
import { InputHardwareProvider } from "./InputHardware";
import "./tokens.css";
import "./style.css";
import "./ux.css";
import "./room-scenes.css";
import "./record-inputs.css";
import "./input-controls.css";
const router = createHashRouter([{ path: "*", element: (
  <Provider><InputHardwareProvider><App /></InputHardwareProvider></Provider>
) }]);
createRoot(document.getElementById("root")!).render(
  <StrictMode><RouterProvider router={router} /></StrictMode>,
);
