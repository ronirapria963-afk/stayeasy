/*
 * StayEasy UI logic (vanilla JavaScript, no framework).
 *
 * WHAT: talks to the two microservices through nginx at /api/rooms/ and
 *       /api/bookings/, renders tables and handles the forms.
 * WHY:  keeping it framework-free means no build step and nothing extra to
 *       test or patch; the interesting parts of this project are the services
 *       and the pipeline, not front-end tooling.
 */
"use strict";

// Base paths of the two APIs (same origin, proxied by nginx).
const ROOMS_API = "/api/rooms/";
const BOOKINGS_API = "/api/bookings/";

// Rooms keyed by id, so the bookings table can show room numbers instead of UUIDs.
let roomsById = {};

/** Shortcut for document.getElementById. */
const $ = (id) => document.getElementById(id);

/**
 * Call an API and return parsed JSON (or null for 204).
 * Throws an Error carrying the API's own error message so it can be shown to the user.
 */
async function api(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (response.status === 204) return null;
  let body = null;
  try {
    body = await response.json();
  } catch (_) {
    // Non-JSON body (for example an nginx 502 page): fall through with body = null.
  }
  if (!response.ok) {
    throw new Error((body && body.error) || `Request failed (${response.status})`);
  }
  return body;
}

/** Show a success or error message at the top of the page for a few seconds. */
function showMessage(text, isError = false) {
  const box = $("message");
  box.textContent = text;
  box.className = isError ? "error" : "success";
  box.hidden = false;
  clearTimeout(showMessage.timer);
  showMessage.timer = setTimeout(() => (box.hidden = true), 5000);
}

/** Create a table cell containing text (textContent avoids HTML injection). */
function cell(text) {
  const td = document.createElement("td");
  td.textContent = text;
  return td;
}

/** Create a small button that runs `handler` when clicked. */
function button(label, handler, cssClass = "") {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.textContent = label;
  if (cssClass) btn.className = cssClass;
  btn.addEventListener("click", handler);
  return btn;
}

// ---------------------------------------------------------------- rooms

/** Load rooms, render the rooms table and refresh the booking form's room list. */
async function loadRooms() {
  const rooms = await api(ROOMS_API);
  roomsById = Object.fromEntries(rooms.map((r) => [r.room_id, r]));

  const body = $("rooms-body");
  body.replaceChildren();
  if (rooms.length === 0) {
    body.innerHTML = '<tr><td colspan="5">No rooms yet. Add one above.</td></tr>';
  }
  for (const room of rooms) {
    const tr = document.createElement("tr");
    tr.append(
      cell(room.number),
      cell(room.type),
      cell(`£${Number(room.price).toFixed(2)}`),
      cell(room.status),
    );
    const actions = document.createElement("td");
    actions.className = "row-actions";
    actions.append(
      button("Edit", () => startEditRoom(room), "secondary"),
      button("Delete", () => deleteRoom(room), "danger"),
    );
    tr.append(actions);
    body.append(tr);
  }

  // Only rooms that are available can be booked.
  const select = $("booking-room");
  select.replaceChildren();
  for (const room of rooms.filter((r) => r.status === "available")) {
    const option = document.createElement("option");
    option.value = room.room_id;
    option.textContent = `${room.number} (${room.type}, £${Number(room.price).toFixed(2)})`;
    select.append(option);
  }
}

/** Fill the room form with an existing room and switch it to "edit" mode. */
function startEditRoom(room) {
  $("room-id").value = room.room_id;
  $("room-number").value = room.number;
  $("room-type").value = room.type;
  $("room-price").value = room.price;
  $("room-status").value = room.status;
  $("room-submit").textContent = "Save changes";
  $("room-cancel").hidden = false;
  $("room-number").focus();
}

/** Return the room form to "add" mode. */
function resetRoomForm() {
  $("room-form").reset();
  $("room-id").value = "";
  $("room-submit").textContent = "Add room";
  $("room-cancel").hidden = true;
}

/** Create (POST) or update (PUT) a room depending on whether room-id is set. */
async function saveRoom(event) {
  event.preventDefault();
  const id = $("room-id").value;
  const payload = {
    number: $("room-number").value.trim(),
    type: $("room-type").value,
    price: $("room-price").value,
    status: $("room-status").value,
  };
  try {
    if (id) {
      await api(ROOMS_API + encodeURIComponent(id), { method: "PUT", body: JSON.stringify(payload) });
      showMessage(`Room ${payload.number} updated.`);
    } else {
      await api(ROOMS_API, { method: "POST", body: JSON.stringify(payload) });
      showMessage(`Room ${payload.number} added.`);
    }
    resetRoomForm();
    await refresh();
  } catch (error) {
    showMessage(error.message, true);
  }
}

/** Delete a room after the user confirms. */
async function deleteRoom(room) {
  if (!window.confirm(`Delete room ${room.number}?`)) return;
  try {
    await api(ROOMS_API + encodeURIComponent(room.room_id), { method: "DELETE" });
    showMessage(`Room ${room.number} deleted.`);
    await refresh();
  } catch (error) {
    showMessage(error.message, true);
  }
}

// ------------------------------------------------------------- bookings

/** Load bookings and render the bookings table. */
async function loadBookings() {
  const bookings = await api(BOOKINGS_API);
  const body = $("bookings-body");
  body.replaceChildren();
  if (bookings.length === 0) {
    body.innerHTML = '<tr><td colspan="5">No bookings yet.</td></tr>';
  }
  for (const booking of bookings) {
    const room = roomsById[booking.room_id];
    const tr = document.createElement("tr");
    tr.append(
      cell(room ? room.number : "(deleted room)"),
      cell(booking.guest_name),
      cell(booking.check_in),
      cell(booking.check_out),
    );
    const actions = document.createElement("td");
    actions.className = "row-actions";
    actions.append(button("Cancel", () => cancelBooking(booking), "danger"));
    tr.append(actions);
    body.append(tr);
  }
}

/** Create a booking from the booking form. The API validates dates and the room. */
async function createBooking(event) {
  event.preventDefault();
  const payload = {
    room_id: $("booking-room").value,
    guest_name: $("booking-guest").value.trim(),
    check_in: $("booking-in").value,
    check_out: $("booking-out").value,
  };
  try {
    await api(BOOKINGS_API, { method: "POST", body: JSON.stringify(payload) });
    showMessage(`Booking created for ${payload.guest_name}.`);
    $("booking-form").reset();
    await refresh();
  } catch (error) {
    showMessage(error.message, true);
  }
}

/** Cancel (delete) a booking after confirmation. */
async function cancelBooking(booking) {
  if (!window.confirm(`Cancel the booking for ${booking.guest_name}?`)) return;
  try {
    await api(BOOKINGS_API + encodeURIComponent(booking.booking_id), { method: "DELETE" });
    showMessage("Booking cancelled.");
    await refresh();
  } catch (error) {
    showMessage(error.message, true);
  }
}

// ---------------------------------------------------------------- start

/** Reload everything. Rooms first, because the bookings table shows room numbers. */
async function refresh() {
  try {
    await loadRooms();
    await loadBookings();
  } catch (error) {
    showMessage(`Could not load data: ${error.message}`, true);
  }
}

/** Show the deployed version in the footer. */
async function loadVersion() {
  try {
    const { version } = await api("/version.json");
    $("app-version").textContent = version;
  } catch (_) {
    $("app-version").textContent = "unknown";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("room-form").addEventListener("submit", saveRoom);
  $("room-cancel").addEventListener("click", resetRoomForm);
  $("booking-form").addEventListener("submit", createBooking);
  loadVersion();
  refresh();
});
