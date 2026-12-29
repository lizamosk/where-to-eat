"use client";
import { type SyntheticEvent, useState } from "react";
import Autocomplete, { createFilterOptions } from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import InputBase from "@mui/material/InputBase";
import Typography from "@mui/material/Typography";
import PlaceIcon from "@mui/icons-material/PlaceOutlined";
import SearchIcon from "@mui/icons-material/Search";
import { type City, countryName, findCity, VALENCIA } from "@/lib/cities";
import type { Query } from "@/lib/discover";
import { store, useStored } from "@/lib/storage";

const filterOptions = createFilterOptions<City>({ stringify: (city) => `${city.name} ${countryName(city.country)}` });

type Props = { cities: City[]; query?: Query; large?: boolean; onSubmit: (query: Query) => void };

export default function SearchForm({ cities, query, large, onSubmit }: Props) {
  const lastCity = useStored("city");
  const [dish, setDish] = useState(query?.dish ?? "");
  const [picked, setPicked] = useState<City>();
  const city = picked ?? findCity(cities, query?.city) ?? findCity(cities, lastCity) ?? VALENCIA;

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    if (!dish.trim()) return;
    store("city", city.name);
    onSubmit({ dish: dish.trim(), city: city.name });
  }

  const cityField = (
    <Autocomplete
      options={cities}
      isOptionEqualToValue={(option, value) => option.name === value.name}
      value={city}
      onChange={(_, value) => setPicked(value)}
      getOptionLabel={(option) => option.name}
      filterOptions={filterOptions}
      disableClearable
      autoHighlight
      sx={{ width: large ? `max(148px, ${city.name.length + 1}ch + 72px)` : { xs: 118, sm: 170 }, flex: "none" }}
      slotProps={{ popper: { placement: large ? "bottom" : "bottom-end", style: { width: 260 } } }}
      renderOption={({ key, ...props }, option) => (
        <Box component="li" key={key} {...props} sx={{ minHeight: 44, gap: 1 }}>
          {option.name}
          <Typography variant="body2" color="textSecondary" sx={{ ml: "auto" }}>
            {countryName(option.country)}
          </Typography>
        </Box>
      )}
      renderInput={({ slotProps, id, disabled }) => (
        <InputBase
          id={id}
          fullWidth
          disabled={disabled}
          ref={slotProps.input.ref}
          className={slotProps.input.className}
          onMouseDown={slotProps.input.onMouseDown}
          startAdornment={large && <PlaceIcon sx={{ mr: 0.75, fontSize: 22 }} />}
          endAdornment={slotProps.input.endAdornment}
          inputProps={{ ...slotProps.htmlInput, "aria-label": "City" }}
          sx={{
            height: 44,
            pr: 3.5,
            borderRadius: "22px",
            "&.Mui-focused": { outline: large ? "3px solid" : "none", outlineColor: "primary.main" },
            fontWeight: large ? 700 : 400,
            color: large ? "text.primary" : "text.secondary",
            "& input": { textOverflow: "ellipsis" },
            "& .MuiAutocomplete-endAdornment": { position: "absolute", right: 0 },
            "& .MuiAutocomplete-popupIndicator": { color: "inherit" },
          }}
        />
      )}
    />
  );
  const button = (
    <IconButton
      type="submit"
      aria-label="Search"
      sx={{
        width: 44,
        height: 44,
        flex: "none",
        color: large ? "#fff" : "text.primary",
        bgcolor: large ? "text.primary" : "transparent",
        "&:hover": { bgcolor: large ? "primary.main" : "action.hover" },
      }}
    >
      <SearchIcon />
    </IconButton>
  );

  return (
    <Box component="form" role="search" onSubmit={submit} sx={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 1 }}>
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          width: "100%",
          height: 56,
          bgcolor: "#fff",
          color: "text.primary",
          border: "2px solid",
          borderColor: "text.primary",
          borderRadius: "28px",
          px: 0.5,
          "&:focus-within": { outline: "3px solid", outlineColor: "primary.main", outlineOffset: 2 },
          "& :focus-visible": { outlineOffset: -3 },
          "& input:focus-visible": { outline: "none" },
        }}
      >
        {!large && button}
        <InputBase
          value={dish}
          onChange={(event) => setDish(event.target.value)}
          placeholder="Fideuà, vegan burger"
          required
          inputProps={{ "aria-label": "Dish", maxLength: 100, enterKeyHint: "search", autoComplete: "off", autoCapitalize: "off" }}
          sx={{
            flex: 1,
            minWidth: 0,
            pl: large ? 2 : 0.5,
            fontSize: 17,
            fontWeight: dish && !large ? 700 : 400,
            "& input": { textOverflow: "ellipsis" },
            "& input::placeholder": { color: "text.secondary", opacity: 1 },
          }}
        />
        {large ? button : cityField}
      </Box>
      {large && cityField}
    </Box>
  );
}
