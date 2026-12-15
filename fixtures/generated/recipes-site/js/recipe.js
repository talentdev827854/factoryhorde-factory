"use strict";

(function () {
  const MIN_SERVINGS = 1;
  const MAX_SERVINGS = 12;

  function renderIngredients(listElement, recipe, servings) {
    const factor = servings / recipe.servings;
    listElement.replaceChildren.apply(listElement, recipe.ingredients.map(function (ingredient) {
      const item = createElement("li", "ingredient");
      item.append(
        createElement("span", "qty", formatQuantity(ingredient.quantity * factor)),
        " ",
        createElement("span", "unit", ingredient.unit),
        " ",
        createElement("span", "ingredient-name", ingredient.name)
      );
      return item;
    }));
  }

  function renderSteps(listElement, steps) {
    listElement.replaceChildren.apply(listElement, steps.map(function (step) {
      return createElement("li", "step", step);
    }));
  }

  function setupServings(recipe) {
    const value = document.getElementById("servings-value");
    const decrease = document.getElementById("servings-decrease");
    const increase = document.getElementById("servings-increase");
    const ingredientList = document.getElementById("ingredient-list");
    let servings = recipe.servings;

    function update() {
      value.textContent = String(servings);
      decrease.setAttribute("aria-disabled", String(servings <= MIN_SERVINGS));
      increase.setAttribute("aria-disabled", String(servings >= MAX_SERVINGS));
      renderIngredients(ingredientList, recipe, servings);
    }

    function change(delta) {
      servings = Math.min(MAX_SERVINGS, Math.max(MIN_SERVINGS, servings + delta));
      update();
    }

    decrease.addEventListener("click", function () { change(-1); });
    increase.addEventListener("click", function () { change(1); });
    update();
  }

  function setupFavourite(recipe) {
    const button = document.getElementById("fav-btn");

    function update(favourite) {
      button.textContent = favourite ? "Remove from favourites" : "Save to favourites";
      button.classList.toggle("is-favourite", favourite);
    }

    button.addEventListener("click", function () {
      update(toggleFavourite(recipe.id));
    });
    update(isFavourite(recipe.id));
  }

  function showRecipe(recipe) {
    document.title = recipe.name + " – Hearth & Spoon";
    document.getElementById("recipe-name").textContent = recipe.name;
    document.getElementById("recipe-category").textContent = recipe.category;
    document.getElementById("recipe-minutes").textContent = recipe.minutes + " min";
    document.getElementById("recipe-description").textContent = recipe.description;

    const image = document.getElementById("recipe-image");
    image.src = recipe.image;
    image.alt = "Illustration of " + recipe.name;

    renderSteps(document.getElementById("step-list"), recipe.steps);
    setupServings(recipe);
    setupFavourite(recipe);
    document.getElementById("recipe-view").hidden = false;
  }

  function showNotFound() {
    document.title = "Recipe not found – Hearth & Spoon";
    document.getElementById("not-found").hidden = false;
  }

  const id = new URLSearchParams(window.location.search).get("id");
  const recipe = id ? findRecipe(id) : undefined;
  if (recipe) {
    showRecipe(recipe);
  } else {
    showNotFound();
  }
})();
