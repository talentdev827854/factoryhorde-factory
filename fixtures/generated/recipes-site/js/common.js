"use strict";

const FAVOURITES_KEY = "hearth-spoon-favourites";

function formatQuantity(value) {
  return String(Math.round(value * 100) / 100);
}

function pluralizeRecipes(count) {
  return count + (count === 1 ? " recipe" : " recipes");
}

function findRecipe(id) {
  return window.RECIPES.find(function (recipe) {
    return recipe.id === id;
  });
}

function getFavourites() {
  try {
    const stored = JSON.parse(localStorage.getItem(FAVOURITES_KEY) || "[]");
    return Array.isArray(stored) ? stored.filter(function (id) { return typeof id === "string"; }) : [];
  } catch (error) {
    return [];
  }
}

function isFavourite(id) {
  return getFavourites().includes(id);
}

function toggleFavourite(id) {
  const favourites = getFavourites();
  const next = favourites.includes(id)
    ? favourites.filter(function (favouriteId) { return favouriteId !== id; })
    : favourites.concat(id);
  localStorage.setItem(FAVOURITES_KEY, JSON.stringify(next));
  return next.includes(id);
}

function createElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) {
    element.className = className;
  }
  if (text !== undefined) {
    element.textContent = text;
  }
  return element;
}
