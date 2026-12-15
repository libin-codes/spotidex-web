import type { ReactNode } from "react";
import type { SpotidexTransport } from "@/api/transport";
import { SpotidexTransportContext } from "./transport-context";

type SpotidexTransportProviderProps = {
  transport: SpotidexTransport;
  children: ReactNode;
};

export function SpotidexTransportProvider({
  transport,
  children,
}: SpotidexTransportProviderProps) {
  return (
    <SpotidexTransportContext.Provider value={transport}>
      {children}
    </SpotidexTransportContext.Provider>
  );
}
