(function (globalScope) {
    "use strict";

    const SUB_DESTINATIONS = [
        "Vũng Tàu",
        "Hội An",
        "Phú Quốc",
        "Đà Lạt",
        "Nha Trang",
        "Sa Pa",
        "Hạ Long",
        "Mũi Né",
        "Phan Thiết",
        "Quy Nhơn",
        "Côn Đảo",
        "Tam Đảo",
        "Mộc Châu",
        "Ninh Bình",
        "Huế",
        "Cần Thơ",
        "Đà Nẵng",
        "Hà Nội",
        "Thành phố Hồ Chí Minh",
        "Đồng Nai",
        "Biên Hòa",
        "Vĩnh Long",
    ];

    function normalizeLocationToken(raw) {
        const cleaned = String(raw || "")
            .replace(/\b(?:tỉnh|tp\.?|thành phố)\b\s*/gi, (m) => (/hồ chí minh/i.test(raw) ? m : ""))
            .replace(/[.,;!?]+$/g, "")
            .replace(/\s+/g, " ")
            .trim();
        if (!cleaned) return "";

        const lower = cleaned.toLowerCase();
        if (/(?:^|\b)(?:tphcm|tp\.?\s*hcm|sài gòn|sai gon|hồ chí minh|ho chi minh)(?:\b|$)/i.test(lower)) {
            return "Thành phố Hồ Chí Minh";
        }
        return cleaned;
    }

    function pickSubDestination(text) {
        if (!text) return "";
        const subMatch = text.match(/khu\s*vực\s+([^,.;\n]+)/i);
        if (subMatch && subMatch[1]) {
            const candidate = subMatch[1].trim();
            const found = SUB_DESTINATIONS.find((d) => candidate.toLowerCase().includes(d.toLowerCase()));
            return found || normalizeLocationToken(candidate);
        }
        const matched = SUB_DESTINATIONS.find((d) => text.toLowerCase().includes(d.toLowerCase()));
        return matched || normalizeLocationToken(text);
    }

    function parseTravelPrompt(prompt) {
        const raw = String(prompt || "").trim();
        const result = {
            prompt: raw,
            origin: "",
            destination: "",
            days: null,
            travelers: null,
            budget: null,
            transport: "",
            pace: "",
            styles: [],
            interests: [],
            special_notes: "",
        };
        if (!raw) return result;

        // 1. Directional "từ <origin> đi/đến/tới <destination>"
        const dirMatch = raw.match(
            /từ\s+([^,.;\n]+?)\s+(?:đi|đến|tới|sang|vào|ra)\s+([^,.;\n]+)/i
        );
        if (dirMatch) {
            result.origin = normalizeLocationToken(dirMatch[1]);
            const rawDestClause = dirMatch[2].trim();
            result.destination = pickSubDestination(rawDestClause);
        } else {
            const destOnlyMatch = raw.match(/(?:đi|đến|tới|ở)\s+([^,.;\n]+)/i);
            if (destOnlyMatch && destOnlyMatch[1]) {
                result.destination = pickSubDestination(destOnlyMatch[1]);
            }
            if (!result.destination) {
                result.destination = pickSubDestination(raw);
            }
        }

        // 2. Days: "3 ngày 2 đêm" -> 3
        const daysMatch = raw.match(/(\d{1,2})\s*ngày/i);
        if (daysMatch) {
            const parsedDays = parseInt(daysMatch[1], 10);
            if (Number.isFinite(parsedDays) && parsedDays >= 1) {
                result.days = Math.min(14, parsedDays);
            }
        }

        // 3. Travelers: "3 người" or sum of "2 người lớn ... 1 trẻ em"
        const totalMatch = raw.match(/(\d{1,2})\s*người(?!\s*lớn)/i);
        if (totalMatch) {
            const n = parseInt(totalMatch[1], 10);
            if (Number.isFinite(n) && n >= 1) result.travelers = Math.min(20, n);
        } else {
            const adultMatch = raw.match(/(\d{1,2})\s*người\s*lớn/i);
            const childMatch = raw.match(/(\d{1,2})\s*(?:trẻ\s*em|bé|em\s*bé)/i);
            const sum = (adultMatch ? parseInt(adultMatch[1], 10) : 0) + (childMatch ? parseInt(childMatch[1], 10) : 0);
            if (sum >= 1) result.travelers = Math.min(20, sum);
        }

        // 4. Budget: "5 triệu đồng" / "5tr" -> 5000000 (avoid matching "1 trẻ")
        const budgetMillionMatch = raw.match(/(\d+(?:[.,]\d+)?)\s*(?:triệu|củ|tr(?![a-zà-ỹđ]))/i);
        if (budgetMillionMatch) {
            const val = parseFloat(budgetMillionMatch[1].replace(",", "."));
            if (Number.isFinite(val) && val > 0) {
                result.budget = Math.round(val * 1000000);
            }
        }

        // 5. Transport
        if (/(?:ô\s*tô|xe\s*hơi|xe\s*riêng|tự\s*lái)/i.test(raw)) {
            result.transport = "car";
        } else if (/máy\s*bay/i.test(raw)) {
            result.transport = "flight";
        } else if (/tàu\s*hỏa/i.test(raw)) {
            result.transport = "train";
        } else if (/xe\s*máy/i.test(raw)) {
            result.transport = "motorbike";
        } else if (/xe\s*khách|xe\s*buýt/i.test(raw)) {
            result.transport = "bus";
        }

        // 6. Pace & Styles / Interests
        if (/(?:nghỉ\s*dưỡng|nghỉ\s*ngơi|thong\s*thả|thư\s*giãn)/i.test(raw)) {
            result.pace = "slow";
        } else if (/(?:khám\s*phá\s*nhiều|phượt|năng\s*động)/i.test(raw)) {
            result.pace = "active";
        }

        const styleMap = [
            { re: /(?:nghỉ\s*dưỡng|nghỉ\s*ngơi|thư\s*giãn)/i, style: "wellness", interest: "Nghỉ dưỡng" },
            { re: /(?:tắm\s*biển|biển|bãi\s*biển)/i, style: "eco", interest: "Biển" },
            { re: /(?:nhiếp\s*ảnh|chụp\s*ảnh|check[- ]?in)/i, style: "photography", interest: "Nhiếp ảnh" },
            { re: /(?:ẩm\s*thực|ăn\s*uống|đặc\s*sản)/i, style: "gastronomy", interest: "Ẩm thực" },
            { re: /(?:văn\s*hóa|di\s*sản|lịch\s*sử)/i, style: "cultural", interest: "Văn hóa" },
            { re: /(?:khám\s*phá|thiên\s*nhiên|núi)/i, style: "adventure", interest: "Thiên nhiên" },
            { re: /(?:gia\s*đình|trẻ\s*em|bé)/i, style: "family", interest: "Gia đình" },
        ];
        styleMap.forEach((entry) => {
            if (entry.re.test(raw)) {
                if (!result.styles.includes(entry.style)) result.styles.push(entry.style);
                if (!result.interests.includes(entry.interest)) result.interests.push(entry.interest);
            }
        });

        // 7. Nuanced constraints -> special_notes
        const notes = [];
        const groupDetail = raw.match(/(\d+\s*người\s*lớn(?:\s*(?:và|,)\s*\d+\s*trẻ\s*em(?:\s*dưới\s*\d+\s*tuổi)?)?)/i);
        if (groupDetail && groupDetail[1]) {
            notes.push(groupDetail[1].trim());
        } else if (/(?:trẻ\s*em\s*dưới\s*\d+\s*tuổi|trẻ\s*em)/i.test(raw)) {
            const childPhrase = raw.match(/(\d*\s*trẻ\s*em(?:\s*dưới\s*\d+\s*tuổi)?)/i);
            if (childPhrase && childPhrase[1]) notes.push(childPhrase[1].trim());
        }
        const petMatch = raw.match(/thú\s*cưng(?:\s*là)?\s*([^,.;\n]+)/i);
        if (petMatch && petMatch[1]) {
            notes.push(`thú cưng: ${petMatch[1].trim()}`);
        }
        if (result.transport === "car") {
            notes.push("có xe ô tô");
        }
        result.special_notes = notes.join(", ");

        return result;
    }

    globalScope.parseTravelPrompt = parseTravelPrompt;
    if (typeof module !== "undefined" && module.exports) {
        module.exports = { parseTravelPrompt, normalizeLocationToken, pickSubDestination };
    }
})(typeof window !== "undefined" ? window : globalThis);
