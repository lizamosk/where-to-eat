import type { CSSProperties } from "react";
import Autocomplete, { createFilterOptions } from "@mui/material/Autocomplete";
import IconButton from "@mui/material/IconButton";
import InputBase from "@mui/material/InputBase";
import Typography from "@mui/material/Typography";
import PlaceIcon from "@mui/icons-material/PlaceOutlined";
import SearchIcon from "@mui/icons-material/Search";
import { useSearchForm } from "@/hooks/search";
import { type City, countryName, isAvailable } from "@/lib/cities";
import type { Query } from "@/lib/discover";
import text from "@/lib/text";
import styles from "@/assets/styles/SearchForm.module.scss";

const filterOptions = createFilterOptions<City>({ stringify: (city) => `${city.name} ${countryName(city.country)}` });

type Props = { cities: City[]; query?: Query; large?: boolean; onSubmit: (query: Query) => void };

export default function SearchForm({ cities, query, large, onSubmit }: Props) {
  const { dish, setDish, city, setCity, submit } = useSearchForm(cities, query, onSubmit);

  const cityField = (
    <Autocomplete
      options={cities}
      isOptionEqualToValue={(option, value) => option.name === value.name}
      value={city}
      onChange={(_, value) => setCity(value)}
      getOptionLabel={(option) => option.name}
      getOptionDisabled={(option) => !isAvailable(option)}
      filterOptions={filterOptions}
      noOptionsText={text.searchForm.unknownCity}
      disableClearable
      autoHighlight
      className={styles.city}
      style={{ "--letters": city.name.length } as CSSProperties}
      slotProps={{
        popper: {
          placement: large ? "bottom" : "bottom-end",
          className: styles.popper,
          modifiers: [{ name: "offset", options: { offset: large ? [0, 8] : [6, 16] } }], // clear of the field and its focus ring
        },
        paper: { className: styles.paper },
        listbox: { className: styles.cities },
      }}
      renderOption={({ key, ...props }, option) => (
        <li key={key} {...props}>
          {option.name}
          <Typography variant="body2" color="textSecondary" className={styles.country}>
            {countryName(option.country)}
          </Typography>
        </li>
      )}
      renderInput={({ slotProps, id, disabled }) => (
        <InputBase
          id={id}
          fullWidth
          disabled={disabled}
          ref={slotProps.input.ref}
          className={`${slotProps.input.className} ${styles.cityInput}`}
          onMouseDown={slotProps.input.onMouseDown}
          startAdornment={large && <PlaceIcon className={styles.pin} />}
          endAdornment={slotProps.input.endAdornment}
          inputProps={{ ...slotProps.htmlInput, "aria-label": text.searchForm.city }}
        />
      )}
    />
  );
  const button = (
    <IconButton type="submit" aria-label={text.searchForm.submit} className={styles.submit}>
      <SearchIcon />
    </IconButton>
  );

  return (
    <form role="search" onSubmit={submit} className={`${styles.form} ${large ? styles.large : ""}`}>
      <div className={styles.field}>
        {!large && button}
        <InputBase
          value={dish}
          onChange={(event) => setDish(event.target.value)}
          placeholder={text.searchForm.example}
          required
          inputProps={{
            "aria-label": text.searchForm.dish,
            maxLength: 100,
            enterKeyHint: "search",
            autoComplete: "off",
            autoCapitalize: "off",
          }}
          className={`${styles.dish} ${dish ? styles.filled : ""}`}
        />
        {large ? button : cityField}
      </div>
      {large && cityField}
    </form>
  );
}
