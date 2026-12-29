"use client";
import { useRef, useState } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import CloseIcon from "@mui/icons-material/Close";
import { allergenValues } from "@/lib/api-types";
import { joinWords } from "@/lib/discover";
import { DARK, RICE } from "@/lib/theme";

const NOTE = "Based on menus and AI, so it can be wrong. With an allergy, ask the restaurant.";
const tick = { width: 22, height: 22, border: "2px solid", borderColor: "text.primary", borderRadius: "6px", bgcolor: "#fff", display: "grid", placeItems: "center" };

type Props = {
  excluded: string[];
  total: number;
  hidden: number;
  unchecked: number;
  onChange: (excluded: string[]) => void;
};

/** "Exclude foods": one line that opens into checkboxes. */
export default function Exclude({ excluded, total, hidden, unchecked, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  const returnFocus = useRef(false); // the focused button goes away, so the opening button takes the focus

  const opener = (node: HTMLButtonElement | null) => {
    if (node && returnFocus.current) {
      returnFocus.current = false;
      node.focus();
    }
  };

  function close() {
    returnFocus.current = true;
    setOpen(false);
  }

  function showAll() {
    if (open) first.current?.focus();
    else returnFocus.current = true;
    onChange([]);
  }

  return (
    <>
      {open ? (
        <Box
          onKeyDown={(event) => event.key === "Escape" && close()}
          sx={{ bgcolor: RICE, borderRadius: "24px", p: 2.25, my: 1, maxWidth: 720 }}
        >
          <Box component="fieldset" aria-describedby="exclude-note" sx={{ border: 0, m: 0, p: 0, minWidth: 0 }}>
            <Typography variant="h2" component="legend" sx={{ p: 0 }}>
              Hide dishes with
            </Typography>
            <Typography id="exclude-note" variant="body2" sx={{ mt: 0.5, mb: 1 }}>
              {NOTE}
            </Typography>
            <Box sx={{ display: "grid", gridTemplateColumns: { xs: "repeat(2, minmax(0, 1fr))", sm: "repeat(3, minmax(0, 1fr))", md: "repeat(4, minmax(0, 1fr))" }, columnGap: 1.5 }}>
              {allergenValues.map((food, index) => (
                <FormControlLabel
                  key={food}
                  label={food[0].toUpperCase() + food.slice(1)}
                  sx={{ m: 0, gap: 1.25, minHeight: 44, overflowWrap: "anywhere", "& .Mui-checked + span": { fontWeight: 700 } }}
                  control={
                    <Checkbox
                      autoFocus={index === 0}
                      slotProps={{ input: { ref: index === 0 ? first : undefined } }}
                      checked={excluded.includes(food)}
                      onChange={(_, checked) => onChange(allergenValues.filter((other) => (other === food ? checked : excluded.includes(other))))}
                      icon={<Box component="span" sx={tick} />}
                      checkedIcon={
                        <Box component="span" sx={{ ...tick, bgcolor: "text.primary", color: "#fff" }}>
                          <CloseIcon sx={{ fontSize: 18 }} />
                        </Box>
                      }
                      sx={{ p: 0, borderRadius: "6px", "&.Mui-focusVisible": { outline: "3px solid", outlineColor: "text.primary", outlineOffset: 2 } }}
                    />
                  }
                />
              ))}
            </Box>
          </Box>
          <Button fullWidth variant="contained" onClick={close} sx={{ ...DARK, mt: 1.5, minHeight: 50 }}>
            Done
          </Button>
        </Box>
      ) : excluded.length ? (
        <>
          <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 1.25 }}>
            <Typography>
              Hiding <b>{joinWords(excluded)}</b>
            </Typography>
            <TextButton key="change" ref={opener} aria-expanded={false} onClick={() => setOpen(true)}>
              Change
            </TextButton>
            <TextButton onClick={showAll}>Show all</TextButton>
          </Box>
          <Typography variant="body2" color="textSecondary">
            {NOTE}
          </Typography>
        </>
      ) : (
        <div>
          <TextButton key="exclude" ref={opener} aria-expanded={false} onClick={() => setOpen(true)}>
            Exclude foods
          </TextButton>
        </div>
      )}
      {unchecked > 0 && (
        <Typography variant="body2" sx={{ mt: 0.5 }}>
          {unchecked === 1 ? "1 dish was not checked, so it is hidden" : `${unchecked} dishes were not checked, so they are hidden`}
          {unchecked < hidden && " too"}.
        </Typography>
      )}
      {hidden === total && (
        <Box sx={{ py: 2.25 }}>
          <Typography variant="h2">{total === 1 ? "The only dish is hidden" : `All ${total} dishes are hidden`}</Typography>
          <Typography color="textSecondary" sx={{ mt: 0.75, mb: 1.25 }}>
            You are hiding {joinWords(excluded)}.
          </Typography>
          <Button variant="outlined" color="inherit" onClick={showAll}>
            Show all dishes
          </Button>
        </Box>
      )}
    </>
  );
}

type TextButtonProps = { children: React.ReactNode; onClick: () => void; ref?: React.Ref<HTMLButtonElement>; "aria-expanded"?: boolean };

export function TextButton(props: TextButtonProps) {
  return <Link component="button" type="button" sx={{ font: "inherit", fontWeight: 600, color: "primary.main", minHeight: 32 }} {...props} />;
}
