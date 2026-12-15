import { useQuery } from "@tanstack/react-query";
import { useSpotidexTransport } from "@/contexts/transport-context";

export function useTrack(trackId: string | null) {
  const transport = useSpotidexTransport();

  return useQuery({
    queryKey: ["track", trackId],
    queryFn: () => transport.fetchTrack(trackId!),
    enabled: !!trackId,
    staleTime: Infinity,
  });
}
