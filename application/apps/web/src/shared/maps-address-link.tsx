export function MapsAddressLink({ address }: { address: string }) {
  const query = new URLSearchParams({ api: "1", query: address.replaceAll("\n", ", ") });
  return (
    <a
      href={`https://www.google.com/maps/search/?${query}`}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`${address} (opens Google Maps in a new tab)`}
    >
      {address}
    </a>
  );
}
