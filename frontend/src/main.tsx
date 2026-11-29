import React from "react";
import ReactDOM from "react-dom/client";
import { Navigate, RouterProvider, createBrowserRouter } from "react-router-dom";

import { AppShell } from "./app/AppShell";
import { SessionProvider } from "./app/SessionProvider";
import { CalendarPage } from "./features/calendar/CalendarPage";
import { ConnectionsPage } from "./features/connections/ConnectionsPage";
import { ManualPage } from "./features/manual/ManualPage";
import { ImportPage } from "./features/import/ImportPage";
import { ImportantPage } from "./features/important/ImportantPage";
import { BinPage } from "./features/bin/BinPage";
import { TasksPage } from "./features/tasks/TasksPage";
import { PreferencesPage } from "./features/preferences/PreferencesPage";
import "./styles.css";

const router = createBrowserRouter([
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/tasks" replace /> },
      { path: "tasks", element: <TasksPage /> },
      { path: "important", element: <ImportantPage /> },
      { path: "bin", element: <BinPage /> },
      { path: "calendar", element: <CalendarPage /> },
      { path: "import", element: <ImportPage /> },
      { path: "connections", element: <ConnectionsPage /> },
      { path: "manual", element: <ManualPage /> },
      { path: "preferences", element: <PreferencesPage /> },
    ],
  },
]);

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <SessionProvider>
      <RouterProvider router={router} />
    </SessionProvider>
  </React.StrictMode>,
);
