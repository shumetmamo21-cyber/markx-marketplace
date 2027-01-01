import type { Cluster } from "node:cluster";

export function howManyProcesses(env: Record<string, string | undefined>): number;
export function tellTheApi(origin: string, extra?: object): () => Promise<unknown>;
export function memoryOfEach(bytesOfAll: number, many: number): number;
export function shareTheWork(cluster: Cluster, many: number, mib: number, extra?: object): void;
