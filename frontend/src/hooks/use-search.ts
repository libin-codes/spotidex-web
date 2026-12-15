import { useQuery } from "@tanstack/react-query";
import { useSpotidexTransport } from "@/contexts/transport-context";

export function useSearch(query: string) {
  const transport = useSpotidexTransport();

  return useQuery({
    queryKey: ["search", query],
    queryFn: () => transport.searchSpotify(query),
    enabled: query.trim().length > 0,
    staleTime: 60_000,
  });
}
