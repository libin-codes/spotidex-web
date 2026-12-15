import { createContext, useContext } from "react";
import {
  defaultSpotidexTransport,
  type SpotidexTransport,
} from "@/api/transport";

export const SpotidexTransportContext = createContext<SpotidexTransport>(
  defaultSpotidexTransport,
);

export function useSpotidexTransport(): SpotidexTransport {
  return useContext(SpotidexTransportContext);
}
