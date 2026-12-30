import { useRef, useState } from "react";
import Typography from "@mui/material/Typography";
import type { MaybePlace } from "@/lib/discover";
import text from "@/lib/text";
import TextButton from "../TextButton";
import PlaceInfo from "./PlaceInfo";
import styles from "@/assets/styles/MaybeList.module.scss";

const SHOWN_AT_FIRST = 10;

export default function MaybeList({ places }: { places: MaybePlace[] }) {
  const [showAll, setShowAll] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  return (
    <section className={styles.section}>
      <Typography variant="h2">{text.maybe.title}</Typography>
      <Typography variant="body2" color="textSecondary">
        {text.maybe.reason}
      </Typography>
      <ul ref={list} className={styles.places}>
        {places.slice(0, showAll ? places.length : SHOWN_AT_FIRST).map((place, index) => (
          <li key={index} className={styles.place}>
            <PlaceInfo place={place} />
          </li>
        ))}
      </ul>
      {!showAll && places.length > SHOWN_AT_FIRST && (
        <TextButton
          onClick={() => {
            list.current?.querySelectorAll("a")[SHOWN_AT_FIRST - 1]?.focus(); // the button goes away
            setShowAll(true);
          }}
        >
          {text.maybe.showAll}
        </TextButton>
      )}
    </section>
  );
}
