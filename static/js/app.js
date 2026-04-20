const body = document.body;

const toggleConfigs = [
    { key: "visionmed-font-large", id: "fontToggle", className: "font-large" },
    { key: "visionmed-dark-mode", id: "darkToggle", className: "theme-dark" },
    { key: "visionmed-high-contrast", id: "contrastToggle", className: "theme-contrast" },
];

function applyStoredPreferences() {
    toggleConfigs.forEach((config) => {
        const button = document.getElementById(config.id);
        const enabled = localStorage.getItem(config.key) === "true";
        body.classList.toggle(config.className, enabled);
        if (button) {
            button.classList.toggle("active", enabled);
            button.setAttribute("aria-pressed", String(enabled));
            button.addEventListener("click", () => {
                const nextState = !body.classList.contains(config.className);
                body.classList.toggle(config.className, nextState);
                localStorage.setItem(config.key, String(nextState));
                button.classList.toggle("active", nextState);
                button.setAttribute("aria-pressed", String(nextState));
            });
        }
    });
}

function setupConditionalFields() {
    document.querySelectorAll("[data-toggle-target]").forEach((element) => {
        const targetId = element.getAttribute("data-toggle-target");
        const target = document.getElementById(targetId);
        if (!target) {
            return;
        }

        const toggleVisibility = () => {
            const shouldShow =
                element.type === "checkbox" ? element.checked : element.value === "Other";
            target.classList.toggle("d-none", !shouldShow);
        };

        element.addEventListener("change", toggleVisibility);
        toggleVisibility();
    });
}

function setupAgeAutofill() {
    const dobField = document.getElementById("dob");
    const ageField = document.getElementById("age");

    if (!dobField || !ageField) {
        return;
    }

    dobField.addEventListener("change", () => {
        if (!dobField.value) {
            return;
        }

        const dob = new Date(dobField.value);
        const today = new Date();
        let age = today.getFullYear() - dob.getFullYear();
        const monthDelta = today.getMonth() - dob.getMonth();

        if (monthDelta < 0 || (monthDelta === 0 && today.getDate() < dob.getDate())) {
            age -= 1;
        }

        if (age >= 0) {
            ageField.value = age;
        }
    });
}

function setupMedicineRows() {
    const addButton = document.getElementById("addMedicineRow");
    const container = document.getElementById("medicineRows");
    const template = document.getElementById("medicineRowTemplate");

    if (!addButton || !container || !template) {
        return;
    }

    addButton.addEventListener("click", () => {
        const fragment = template.content.cloneNode(true);
        container.appendChild(fragment);
    });

    container.addEventListener("click", (event) => {
        const trigger = event.target.closest(".remove-medicine-row");
        if (!trigger) {
            return;
        }

        const rows = container.querySelectorAll(".medicine-row");
        if (rows.length === 1) {
            rows[0].querySelectorAll("input").forEach((input) => {
                if (input.type !== "time") {
                    input.value = "";
                }
            });
            rows[0].querySelectorAll("select").forEach((select) => {
                select.selectedIndex = 0;
            });
            return;
        }

        trigger.closest(".medicine-row")?.remove();
    });
}

function speakText(text) {
    if (!text || !("speechSynthesis" in window)) {
        return;
    }

    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 0.95;
    utterance.pitch = 1;
    window.speechSynthesis.speak(utterance);
}

function playReminderAudio(audioUrl, fallbackText) {
    if (!audioUrl) {
        speakText(fallbackText);
        return;
    }

    const audio = new Audio(audioUrl);
    audio.play().catch(() => speakText(fallbackText));
}

function setupVoiceAssistant() {
    const button = document.getElementById("voiceAssistantButton");
    if (!button) {
        return;
    }

    button.addEventListener("click", () => {
        speakText(button.dataset.summary);
    });
}

function setupScheduleActions() {
    document.querySelectorAll(".mark-taken-button").forEach((button) => {
        button.addEventListener("click", async () => {
            const logId = button.dataset.logId;
            const response = await fetch(`/api/logs/${logId}/taken`, {
                method: "POST",
            });

            if (!response.ok) {
                return;
            }

            const row = button.closest("[data-log-row]");
            const badge = row?.querySelector("[data-status-badge]");
            const takenLabel = row?.querySelector("[data-taken-label]");

            if (badge) {
                badge.className = "badge rounded-pill text-bg-success";
                badge.textContent = "Taken";
            }

            button.classList.add("d-none");
            takenLabel?.classList.remove("d-none");
        });
    });
}

async function checkDueReminders(forceSpeak = false) {
    if (!window.visionMedDashboard) {
        return;
    }

    const patientId = window.visionMedDashboard.patientId;
    const response = await fetch(`/api/reminders?patient_id=${patientId}`);
    if (!response.ok) {
        return;
    }

    const data = await response.json();
    const storageKey = `visionmed-announced-${patientId}`;
    const announced = new Set(JSON.parse(sessionStorage.getItem(storageKey) || "[]"));

    for (const reminder of data.reminders) {
        if (!forceSpeak && announced.has(reminder.id)) {
            continue;
        }

        const audioResponse = await fetch(`/api/reminder-audio/${reminder.id}`);
        if (!audioResponse.ok) {
            speakText(reminder.text);
        } else {
            const audioData = await audioResponse.json();
            playReminderAudio(audioData.audio_url, audioData.text || reminder.text);
        }

        announced.add(reminder.id);
    }

    sessionStorage.setItem(storageKey, JSON.stringify(Array.from(announced)));
}

function setupReminderPolling() {
    if (!window.visionMedDashboard) {
        return;
    }

    checkDueReminders();
    window.setInterval(() => checkDueReminders(false), 60000);
}

function setupAnalyticsCharts() {
    if (!window.visionMedAnalytics || typeof Chart === "undefined") {
        return;
    }

    const weeklyCanvas = document.getElementById("weeklyChart");
    const statusCanvas = document.getElementById("statusChart");
    const analytics = window.visionMedAnalytics;

    if (weeklyCanvas) {
        new Chart(weeklyCanvas, {
            type: "bar",
            data: {
                labels: analytics.weekly_labels,
                datasets: [{
                    label: "Completion %",
                    data: analytics.weekly_scores,
                    backgroundColor: ["#123e71", "#165a97", "#177ab8", "#0d9488", "#16a34a", "#4ade80", "#9ee2a6"],
                    borderRadius: 16,
                }],
            },
            options: {
                plugins: {
                    legend: {
                        display: false,
                    },
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        max: 100,
                        ticks: {
                            callback: (value) => `${value}%`,
                        },
                    },
                },
            },
        });
    }

    if (statusCanvas) {
        new Chart(statusCanvas, {
            type: "doughnut",
            data: {
                labels: Object.keys(analytics.status_breakdown),
                datasets: [{
                    data: Object.values(analytics.status_breakdown),
                    backgroundColor: ["#16a34a", "#dc2626", "#f59e0b"],
                    borderWidth: 0,
                }],
            },
            options: {
                plugins: {
                    legend: {
                        position: "bottom",
                    },
                },
            },
        });
    }
}

function setupScannerVoiceResponse() {
    if (!window.visionMedScanner || !window.visionMedScanner.autoSpeak) {
        return;
    }

    playReminderAudio(window.visionMedScanner.audioUrl, window.visionMedScanner.voiceText);
}

document.addEventListener("DOMContentLoaded", () => {
    applyStoredPreferences();
    setupConditionalFields();
    setupAgeAutofill();
    setupMedicineRows();
    setupVoiceAssistant();
    setupScheduleActions();
    setupReminderPolling();
    setupAnalyticsCharts();
    setupScannerVoiceResponse();
});
