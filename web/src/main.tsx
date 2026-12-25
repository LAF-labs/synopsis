import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "./design/tokens.css";
import "./design/ui.css";
import "./styles/app.css";
import "./styles/record.css";
import { createRoot } from "react-dom/client";
import { App } from "./App";

createRoot(document.getElementById("root") as HTMLElement).render(<App />);
