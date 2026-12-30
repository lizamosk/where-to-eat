import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import PlaceIcon from "@mui/icons-material/PlaceOutlined";
import type { MaybePlace } from "@/lib/discover";
import { formatDistance } from "@/lib/format";
import text from "@/lib/text";
import styles from "@/assets/styles/places.module.scss";

export default function PlaceInfo({ place, small = false }: { place: MaybePlace; small?: boolean }) {
  const mapLink = (label: string) => (
    <Link href={place.maps_url} target="_blank" rel="noopener" className={styles.mapLink}>
      <PlaceIcon />
      {label}
    </Link>
  );
  return (
    <>
      <div className={styles.nameAndDistance}>
        {small ? mapLink(place.name) : place.name}
        {place.distance_m != null && <span className={styles.distance}>{formatDistance(place.distance_m)}</span>}
      </div>
      {!small && (
        <Typography variant="body2" component="div">
          {mapLink(place.address ?? text.places.openMap)}
        </Typography>
      )}
    </>
  );
}
