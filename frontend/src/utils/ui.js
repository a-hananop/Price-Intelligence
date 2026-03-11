export function formatDistanceMeters(meters) {
  if (!Number.isFinite(meters)) return "";
  if (meters >= 1000) return `${(meters / 1000).toFixed(1)} km`;
  return `${Math.round(meters)} m`;
}

export function formatEtaMinutes(minutes) {
  const total = Math.round(Number(minutes) || 0);
  if (!Number.isFinite(total) || total <= 0) return "0m";
  const hours = Math.floor(total / 60);
  const mins = total % 60;
  if (hours) {
    return mins ? `${hours}h ${mins}m` : `${hours}h`;
  }
  return `${total}m`;
}
