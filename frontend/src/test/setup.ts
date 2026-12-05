import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// Route chunks (charts, 3D) are lazy-loaded; give async queries room on slow CI machines.
configure({ asyncUtilTimeout: 15000 });

afterEach(() => cleanup());
