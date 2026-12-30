import type { ReactNode } from "react";
import { useTwoColumns } from "@/hooks/places";
import type { Place } from "@/lib/discover";
import CardRow from "./CardRow";
import VirtualCardList from "./VirtualCardList";

const MIN_VIRTUAL_PLACES = 11;

type Props = { places: Place[]; estimatedHeight: number; children: (place: Place) => ReactNode };

export default function CardList({ estimatedHeight, ...props }: Props) {
  const columns = useTwoColumns() ? 2 : 1;
  const rowCount = Math.ceil(props.places.length / columns);
  if (props.places.length >= MIN_VIRTUAL_PLACES)
    return <VirtualCardList {...props} estimatedHeight={estimatedHeight} columns={columns} rowCount={rowCount} />;
  return (
    <div role="list">
      {Array.from({ length: rowCount }, (_, row) => (
        <CardRow key={row} {...props} columns={columns} row={row} />
      ))}
    </div>
  );
}
