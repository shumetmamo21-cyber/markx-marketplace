import type { ServerResponse } from "node:http";

export const MARK: string;
export function withMediaOrigin<T>(value: T, origin: string): T;
export function writeMediaOrigin(origin: string, answers?: Pick<ServerResponse, "setHeader" | "appendHeader" | "writeHead">): void;
