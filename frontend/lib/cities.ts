import type { components } from "./api-types";

export type City = components["schemas"]["CityAnswer"];

export const VALENCIA: City = { name: "Valencia", country: "ES" };

/** Only Valencia has menus for now. */
export const isAvailable = (city: City) => city.name === VALENCIA.name;

const countries = new Intl.DisplayNames("en", { type: "region" });
export const countryName = (code: string) => countries.of(code) ?? code;

export const findCity = (cities: City[], name?: string | null) => cities.find((city) => city.name === name);
