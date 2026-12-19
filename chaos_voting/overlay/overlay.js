import {large, small} from "./fonts.js";

const fire = [[255, 200, 0], [255, 0, 0]];
const lilac = [[200, 200, 255], [160, 160, 225]];
const white = [[255, 255, 255], [255, 255, 255]];
const urgent = [[255, 95, 32], [255, 0, 0]];

function lettering(element, text, size, palette = fire, font = large) {
    const key = [text, size, font.width, ...palette].join("|");
    if (element.dataset.key === key) return;
    element.dataset.key = key;
    element.replaceChildren();
    const letters = [...text.toUpperCase()];
    const unsupported = letters.some(letter => letter !== " " && !font.glyphs[letter]);
    element.classList.toggle("fallback", unsupported);
    if (unsupported) {
        element.textContent = text;
        return;
    }

    const canvas = document.createElement("canvas");
    const advance = font.width + 1;
    canvas.width = letters.length * advance - 1;
    canvas.height = font.height;
    // Scale each source pixel to the 4:7 aspect ratio used on a CRT.
    const aspect = canvas.width * 4 / (canvas.height * 7);
    canvas.style.aspectRatio = String(aspect);
    canvas.style.width = size * aspect + "rem";
    canvas.setAttribute("aria-label", text);
    const ctx = canvas.getContext("2d");
    const [top, bottom] = palette;
    for (let y = 0; y < font.height; y++) {
        const color = top.map((v, i) => Math.round(v + (bottom[i] - v) * y / (font.height - 1)));
        const ink = {
            o: "#000008",
            "+": "rgb(" + color.map(v => Math.round(v / 2)).join(",") + ")",
            "#": "rgb(" + color.join(",") + ")",
        };
        letters.forEach((letter, index) => {
            if (letter === " ") return;
            const glyph = font.glyphs[letter];
            for (let x = 0; x < font.width; x++) {
                const pixel = glyph[y * font.width + x];
                if (pixel === ".") continue;
                ctx.fillStyle = ink[pixel];
                ctx.fillRect(index * advance + x, y, 1, 1);
            }
        });
    }
    element.append(canvas);
}

const panel = document.querySelector("main");
const list = document.querySelector("ol");
const footer = document.querySelector("footer");
const message = document.querySelector("p");
const winnerName = footer.querySelector("span");

function fitPanel() {
    if (panel.hidden) return;
    // Keep the frame full width. Only the lettering and spacing scale with the height.
    const root = document.documentElement;
    let unit = innerWidth / 100;
    root.style.fontSize = unit + "px";
    // A name constrained by its column may need another pass as the columns widen.
    for (let pass = 0; pass < 5; pass++) {
        const height = panel.getBoundingClientRect().height;
        if (height <= innerHeight) break;
        unit *= (innerHeight - 1) / height;
        root.style.fontSize = unit + "px";
    }
}

window.addEventListener("resize", fitPanel);

const clock = document.querySelector("#clock");
const headerSize = 8.5;
lettering(document.querySelector("h1"), "Chaos Vote", headerSize);
lettering(footer.querySelector("small"), "Last winner", 2.9, lilac, small);

const lineLimit = 20;

function effectName(element, text) {
    if (element.dataset.effect === text) return;
    element.dataset.effect = text;
    element.replaceChildren();
    const chars = [...(text.replace(/-+/g, " ").trim() || text)];
    const size = chars.length > lineLimit ? 5.4 : 6.7;
    while (chars.length) {
        let length = Math.min(chars.length, lineLimit);
        if (chars.length > lineLimit) {
            const part = chars.slice(0, lineLimit);
            const split = chars[lineLimit] === " " ? lineLimit + 1
                : Math.max(part.lastIndexOf(" "), part.lastIndexOf("_")) + 1;
            if (split) length = split;
        }
        const line = document.createElement("div");
        lettering(line, chars.splice(0, length).join("").trim(), size);
        element.append(line);
    }
}

function addRow() {
    const row = document.createElement("li");
    for (const tag of ["i", "b", "span", "strong"]) row.append(document.createElement(tag));
    row.querySelector("span").className = "name";
    list.append(row);
}

function statusMessage(element, text) {
    if (element.dataset.key === text) return;
    element.dataset.key = text;
    element.replaceChildren();
    const lines = [""];
    const printable = text.replaceAll("…", "...").replaceAll(";", ",");
    for (const word of printable.split(" ")) {
        const last = lines.length - 1;
        const candidate = (lines[last] + " " + word).trim();
        if (lines[last] && candidate.length > 26) lines.push(word);
        else lines[last] = candidate;
    }
    for (const line of lines) {
        const part = document.createElement("span");
        lettering(part, line, 3.2, white, small);
        element.append(part);
    }
}

function showOptions(state, votes) {
    const total = votes.reduce((sum, count) => sum + count, 0);
    const high = Math.max(...votes);
    const unique = votes.filter(count => count === high).length === 1;
    while (list.children.length > votes.length) list.lastChild.remove();
    state.options.forEach((option, index) => {
        if (!list.children[index]) addRow();
        const row = list.children[index];
        const [bar, number, name, count] = row.children;
        row.classList.toggle("leading", state.seconds !== null ? unique && option.votes === high
                                            : option.name === state.winner);
        bar.style.setProperty("--share", total ? option.votes / total : 0);
        lettering(number, String(option.number), 5, white, small);
        effectName(name, option.name);
        lettering(count, String(option.votes), 5, white, small);
    });
}

let lastLayout;
let lastVotes;

function show(state) {
    const {seconds, options, winner} = state;
    const timer = seconds > 0
        ? Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0") : "";
    if (timer) lettering(clock, timer, headerSize, seconds <= 5 ? urgent : fire);

    // Monospaced digits only affect layout when their count changes.
    const status = seconds === 0 ? "Closing voting..." : state.message;
    const layout = JSON.stringify([timer.length, timer ? null : status, winner,
        options.map(({name, votes}) => [name, String(votes).length])]);
    const votes = options.map(option => option.votes);
    const counts = votes.join(",");
    const resize = panel.hidden || layout !== lastLayout;
    if (resize || counts !== lastVotes) {
        showOptions(state, votes);
        lastVotes = counts;
    }
    if (!resize) return;

    clock.hidden = !timer;
    if (timer) {
        const choices = options.map(option => option.number).join(" / ");
        lettering(message, "Vote in chat  " + choices, 3.5, white, small);
    } else {
        statusMessage(message, status);
    }
    footer.hidden = !winner;
    if (winner) effectName(winnerName, winner);
    panel.hidden = false;
    fitPanel();
    lastLayout = layout;
}

function connect() {
    const socket = new WebSocket("ws://" + location.host + "/state");
    socket.onmessage = event => {
        try {
            show(JSON.parse(event.data));
        } catch {
            panel.hidden = true;
            socket.close();
        }
    };
    socket.onclose = () => {
        panel.hidden = true;
        setTimeout(connect, 1000);
    };
}
connect();
