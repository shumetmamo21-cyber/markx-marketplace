export function webEnvironmentProblems(env: Record<string, string | undefined>): string[];
export function webEnvironmentWarnings(env: Record<string, string | undefined>): string[];
export function botCheckOff(env: Record<string, string | undefined>): boolean;
export const BOT_CHECK_OFF_WARNING: string[];
