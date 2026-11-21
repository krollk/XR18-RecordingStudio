import { createRoot } from "react-dom/client";
import { ToastProvider } from "./Feedback";
import { SharedShowtime } from "./SharedShowtime";
import "./tokens.css";
import "./style.css";
import "./ux.css";
import "./appearance.css";

createRoot(document.getElementById("root")!).render(<ToastProvider><SharedShowtime embedded /></ToastProvider>);
