export type SpotifyContentType = "track" | "playlist" | "album";

export type ParsedSpotifyUrl = {
  type: SpotifyContentType;
  id: string;
};

const URL_REGEX =
  /open\.spotify\.com\/(?:intl-[a-z0-9-]+\/)?(track|playlist|album)\/([a-zA-Z0-9]+)/i;
const URI_REGEX = /spotify:(track|playlist|album):([a-zA-Z0-9]+)/i;

export function parseSpotifyUrl(input: string): ParsedSpotifyUrl | null {
  const trimmed = input.trim();
  if (!trimmed) return null;

  const urlMatch = trimmed.match(URL_REGEX);
  if (urlMatch) {
    return {
      type: urlMatch[1].toLowerCase() as SpotifyContentType,
      id: urlMatch[2],
    };
  }

  const uriMatch = trimmed.match(URI_REGEX);
  if (uriMatch) {
    return {
      type: uriMatch[1].toLowerCase() as SpotifyContentType,
      id: uriMatch[2],
    };
  }

  return null;
}
