import Image from "next/image";
import Skeleton from "@mui/material/Skeleton";
import Typography from "@mui/material/Typography";
import type { Query } from "@/lib/discover";
import text, { fill } from "@/lib/text";
import styles from "@/assets/styles/SearchLoading.module.scss";

export default function SearchLoading({ dish, city }: Query) {
  return (
    <>
      <div className={styles.banner}>
        <div className={styles.paella}>
          <Image src="/paella-filling.svg" alt="" width={96} height={96} loading="eager" />
        </div>
        <div>
          <Typography variant="h2" component="h1">
            {fill(text.search.looking, { dish, city })}
          </Typography>
          <Typography className={styles.text}>{text.search.lookingWhere}</Typography>
        </div>
      </div>
      <div aria-hidden className={styles.cards}>
        {[0, 1, 2, 3].map((n) => (
          <div key={n} className={styles.card}>
            <div className={styles.cardTop}>
              <Skeleton variant="circular" className={styles.pan} />
              <div className={styles.lines}>
                <Skeleton className={styles.name} />
                <Skeleton className={styles.half} />
                <Skeleton className={styles.wide} />
              </div>
            </div>
            <Skeleton className={styles.place} />
            <Skeleton className={styles.address} />
          </div>
        ))}
      </div>
    </>
  );
}
