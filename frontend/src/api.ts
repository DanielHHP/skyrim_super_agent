export type ReadyState = "ready" | "unavailable";

type ReadyEnvelope = {
  data?: {
    status?: string;
    database?: string;
  };
};

// Relative path only: Vite proxies it in development and Nginx forwards it
// in Compose, so the backend always receives /api/v1/....
export async function fetchReady(
  signal?: AbortSignal,
): Promise<ReadyState> {
  const response = await fetch("/api/v1/health/ready", { signal });

  if (!response.ok) {
    return "unavailable";
  }

  const body = (await response.json()) as ReadyEnvelope;
  return body.data?.status === "ready" &&
    body.data.database === "up"
    ? "ready"
    : "unavailable";
}
