document.getElementById("menuToggle")?.addEventListener("click", () => document.body.classList.toggle("menu-open"));

const page = document.querySelector(".page-container")?.dataset.page;

function show(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

async function loadWeather(city) {
  const loading = document.getElementById("loading");
  const error = document.getElementById("error");
  const content = document.getElementById("weatherContent");
  loading?.classList.remove("d-none");
  error?.classList.add("d-none");
  content?.classList.add("d-none");
  try {
    const url = city ? `/api/weather?city=${encodeURIComponent(city)}` : "/api/weather";
    const response = await fetch(url);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Weather request failed.");
    show("locationName", data.location.city);
    show("updated", `Updated ${data.last_updated}`);
    show("condition", data.current.condition);
    show("temperature", data.current.temperature == null ? "N/A" : `${data.current.temperature}°C`);
    show("feels", data.current.feels_like == null ? "" : `Feels like ${data.current.feels_like}°C`);
    show("humidity", data.current.humidity == null ? "N/A" : `${data.current.humidity}%`);
    show("wind", data.current.wind_speed == null ? "N/A" : `${data.current.wind_speed} km/h`);
    show("rain", data.current.rainfall == null ? "N/A" : `${data.current.rainfall} mm`);
    show("todayCondition", data.today.condition);
    show("todayTemp", `${data.today.temp_min}° – ${data.today.temp_max}°C`);
    show("todayRain", `${data.today.rain_prob}% chance · ${data.today.rain_mm} mm`);
    show("tomorrowCondition", data.tomorrow.condition);
    show("tomorrowTemp", `${data.tomorrow.temp_min}° – ${data.tomorrow.temp_max}°C`);
    show("tomorrowRain", `${data.tomorrow.rain_prob}% chance · ${data.tomorrow.rain_mm} mm`);
    content?.classList.remove("d-none");
  } catch (err) {
    if (error) {
      error.textContent = err.message;
      error.classList.remove("d-none");
    }
  } finally {
    loading?.classList.add("d-none");
  }
}

if (page === "dashboard" || page === "weather") {
  loadWeather();
  document.getElementById("citySearch")?.addEventListener("submit", event => {
    event.preventDefault();
    loadWeather(document.getElementById("cityInput").value.trim());
  });
}

if (page === "chat") {
  const messages = document.getElementById("chatMessages");
  const form = document.getElementById("chatForm");
  const input = document.getElementById("chatInput");
  function addMessage(text, kind) {
    const div = document.createElement("div");
    div.className = `message ${kind}`;
    div.textContent = text;
    messages.appendChild(div);
    messages.scrollTop = messages.scrollHeight;
  }
  async function ask(text) {
    if (!text.trim()) return;
    addMessage(text, "user");
    const loading = document.createElement("div");
    loading.className = "message bot";
    loading.textContent = "Thinking...";
    messages.appendChild(loading);
    try {
      const response = await fetch("/api/chat", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({message:text})});
      const data = await response.json();
      loading.textContent = response.ok ? data.answer : (data.error || "Chat unavailable.");
    } catch (err) {
      loading.textContent = `Chat unavailable: ${err.message}`;
    }
  }
  form.addEventListener("submit", event => { event.preventDefault(); ask(input.value); input.value = ""; });
  document.querySelectorAll(".suggestions button").forEach(button => button.addEventListener("click", () => ask(button.textContent)));
}

if (page === "email") {
  async function loadEmail() {
    const response = await fetch("/api/email");
    const data = await response.json();
    show("authorizedEmail", data.authorized_email || "No authorized recipient configured");
    const select = document.getElementById("emailRecipient");
    select.innerHTML = data.authorized_emails.map(email => `<option value="${email}">${email}</option>`).join("");
    document.getElementById("emailHistory").innerHTML = data.history.length ? data.history.map(row =>
      `<tr><td>${row.recipient}</td><td>${row.day_target}</td><td><span class="badge ${row.status === "sent" ? "text-bg-success" : "text-bg-danger"}">${row.status}</span></td><td>${row.sent_at}</td></tr>`
    ).join("") : '<tr><td colspan="4" class="text-muted">No sending history</td></tr>';
  }
  loadEmail();
  document.getElementById("sendEmail").addEventListener("click", async () => {
    const button = document.getElementById("sendEmail");
    const alert = document.getElementById("emailAlert");
    button.disabled = true;
    alert.className = "alert mt-3 alert-info";
    alert.textContent = "Sending...";
    alert.classList.remove("d-none");
    try {
      const response = await fetch("/api/email/send", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({
        recipient: document.getElementById("emailRecipient").value,
        day: document.getElementById("emailDay").value
      })});
      const data = await response.json();
      alert.className = `alert mt-3 ${response.ok ? "alert-success" : "alert-danger"}`;
      alert.textContent = response.ok ? data.message : data.error;
      loadEmail();
    } catch (err) {
      alert.className = "alert mt-3 alert-danger";
      alert.textContent = `Email send failed: ${err.message}`;
    } finally {
      button.disabled = false;
    }
  });
}

if (page === "settings") {
  async function loadSchedules() {
    const response = await fetch("/api/schedules");
    const data = await response.json();
    show("schedulerStatus", data.running ? "Scheduler running" : "Scheduler stopped");
    document.getElementById("scheduleRows").innerHTML = data.schedules.length ? data.schedules.map(row => {
      const when = row.kind === "daily" ? `Daily ${row.daily_time || ""}` : (row.run_at || "");
      return `<tr><td>${row.id}</td><td>${when}<br><small>${row.city || ""}</small></td><td>${row.recipient}</td><td>${row.next_run || "—"}</td><td><button class="btn btn-sm ${row.active ? "btn-success" : "btn-outline-secondary"} schedule-toggle" data-id="${row.id}">${row.active ? "Enabled" : "Disabled"}</button></td></tr>`;
    }).join("") : '<tr><td colspan="5" class="text-muted">No schedules</td></tr>';
  }
  loadSchedules();
  document.getElementById("refreshSchedules").addEventListener("click", loadSchedules);
  document.getElementById("scheduleRows").addEventListener("click", async event => {
    if (!event.target.classList.contains("schedule-toggle")) return;
    await fetch(`/api/schedules/${event.target.dataset.id}/toggle`, {method:"POST"});
    loadSchedules();
  });
  document.getElementById("locationForm").addEventListener("submit", async event => {
    event.preventDefault();
    const alert = document.getElementById("locationAlert");
    const response = await fetch("/api/location", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({city:document.getElementById("settingsCity").value})});
    const data = await response.json();
    alert.className = `alert mt-3 ${response.ok ? "alert-success" : "alert-danger"}`;
    alert.textContent = response.ok ? `Saved ${data.location.city}` : data.error;
    alert.classList.remove("d-none");
  });
}

if (page === "lifestyle") {
  function statusClass(status) {
    const value = String(status).toLowerCase();
    if (value === "suitable") return "status-green";
    if (value === "caution") return "status-yellow";
    return "status-red";
  }
  function listItems(id, items) {
    document.getElementById(id).innerHTML = (items || []).map(item => `<li>${item}</li>`).join("");
  }
  async function loadLifestyle() {
    const loading = document.getElementById("lifestyleLoading");
    const error = document.getElementById("lifestyleError");
    const content = document.getElementById("lifestyleContent");
    loading.classList.remove("d-none");
    error.classList.add("d-none");
    content.classList.add("d-none");
    try {
      const response = await fetch("/api/lifestyle");
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Lifestyle advice unavailable.");
      const advice = data.lifestyle;
      show("lifestyleLocation", data.location.city);
      show("lifestyleUpdated", `Last updated ${data.last_updated}`);
      show("advisorTemperature", data.current.temperature == null ? "N/A" : `${data.current.temperature}°C`);
      show("advisorCondition", data.current.condition);
      show("advisorDetails", `Feels ${data.current.feels_like}°C · Humidity ${data.current.humidity}% · Rain ${data.today.rain_prob}% · UV ${data.today.uv_max}`);
      listItems("advisorClothing", advice.clothing);
      listItems("advisorPrecautions", data.ai_precautions ? [data.ai_precautions] : advice.precautions);
      const walkingStatus = document.getElementById("walkingStatus");
      walkingStatus.textContent = advice.walking.status;
      walkingStatus.className = `status-badge ${statusClass(advice.walking.status)}`;
      show("walkingDetails", `${advice.walking.time} · ${advice.walking.duration}. ${advice.walking.safety}`);
      const cyclingStatus = document.getElementById("cyclingStatus");
      cyclingStatus.textContent = advice.cycling.status;
      cyclingStatus.className = `status-badge ${statusClass(advice.cycling.status)}`;
      show("cyclingDetails", `${advice.cycling.time} · ${advice.cycling.duration}. ${advice.cycling.safety}`);
      show("outdoorTime", advice.outdoor.available ? `Walking: ${advice.outdoor.walking} · Cycling: ${advice.outdoor.cycling}` : advice.outdoor.message);
      content.classList.remove("d-none");
    } catch (err) {
      error.textContent = err.message;
      error.classList.remove("d-none");
    } finally {
      loading.classList.add("d-none");
    }
  }
  loadLifestyle();
  document.getElementById("generateAdvice").addEventListener("click", loadLifestyle);
  document.getElementById("refreshLifestyle").addEventListener("click", loadLifestyle);
  document.getElementById("sendLifestyleEmail").addEventListener("click", async event => {
    event.currentTarget.disabled = true;
    const error = document.getElementById("lifestyleError");
    try {
      const response = await fetch("/api/lifestyle/email", {method:"POST"});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Email failed.");
      error.className = "alert alert-success";
      error.textContent = data.message;
      error.classList.remove("d-none");
    } catch (err) {
      error.className = "alert alert-danger";
      error.textContent = err.message;
      error.classList.remove("d-none");
    } finally {
      event.currentTarget.disabled = false;
    }
  });
}
