import { useVirtualRows } from "@/hooks/places";
import CardRow, { type CardRowProps } from "./CardRow";
import styles from "@/assets/styles/places.module.scss";

type Props = Omit<CardRowProps, "row"> & { estimatedHeight: number; rowCount: number };

export default function VirtualCardList({ estimatedHeight, rowCount, ...props }: Props) {
  const { top, measureTop, virtualizer } = useVirtualRows(rowCount, estimatedHeight);
  return (
    <div role="list" ref={measureTop} className={styles.virtualList} style={{ height: virtualizer.getTotalSize() }}>
      {virtualizer.getVirtualItems().map(({ key, index, start }) => (
        <div
          key={key}
          role="none"
          data-index={index}
          ref={virtualizer.measureElement}
          className={styles.virtualRow}
          style={{ top: start - top }} // with a transform "Show less" would not stick
        >
          <CardRow {...props} row={index} />
        </div>
      ))}
    </div>
  );
}
