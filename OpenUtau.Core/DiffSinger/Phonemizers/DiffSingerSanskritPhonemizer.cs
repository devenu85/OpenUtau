using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using OpenUtau.Api;
using OpenUtau.Core.G2p;

namespace OpenUtau.Core.G2p {
    /// <summary>
    /// Rule-based Devanagari G2P for Sanskrit, Awadhi (Hanuman Chalisa), and Hindi devotional singing.
    /// Produces the 52-phoneme SphereVani-SA Indic-ASCII inventory.
    /// </summary>
    public class SanskritG2p : IG2p {
        static readonly Regex kNonDevanagari = new Regex(@"[^\u0900-\u097F]");

        public static readonly string[] Vowels = new[] {
            "a", "aa", "i", "ii", "u", "uu", "ri", "e", "ai", "o", "au",
            "aN", "aaN", "iN", "iiN", "uN", "uuN", "eN", "oN",
        };

        public static readonly string[] Consonants = new[] {
            "k", "kh", "g", "gh", "ng",
            "ch", "chh", "j", "jh", "ny",
            "T", "Th", "D", "Dh", "N",
            "t", "th", "d", "dh", "n",
            "p", "ph", "b", "bh", "m",
            "y", "r", "l", "v",
            "sh", "Sh", "s", "h",
        };

        private static readonly HashSet<string> VowelSet = new HashSet<string>(Vowels);
        private static readonly HashSet<string> GlideSet = new HashSet<string>(new[] { "y", "r", "l", "v" });
        private static readonly HashSet<string> ValidSet = new HashSet<string>(Vowels.Concat(Consonants));

        private static readonly Dictionary<char, string> IndepVowels = new Dictionary<char, string> {
            ['अ'] = "a", ['आ'] = "aa", ['इ'] = "i", ['ई'] = "ii", ['उ'] = "u", ['ऊ'] = "uu",
            ['ऋ'] = "ri", ['ए'] = "e", ['ऐ'] = "ai", ['ओ'] = "o", ['औ'] = "au",
        };

        private static readonly Dictionary<char, string> Matras = new Dictionary<char, string> {
            ['ा'] = "aa", ['ि'] = "i", ['ी'] = "ii", ['ु'] = "u", ['ू'] = "uu",
            ['ृ'] = "ri", ['े'] = "e", ['ै'] = "ai", ['ो'] = "o", ['ौ'] = "au",
        };

        private static readonly Dictionary<char, string> DevConsonants = new Dictionary<char, string> {
            ['क'] = "k", ['ख'] = "kh", ['ग'] = "g", ['घ'] = "gh", ['ङ'] = "ng",
            ['च'] = "ch", ['छ'] = "chh", ['ज'] = "j", ['झ'] = "jh", ['ञ'] = "ny",
            ['ट'] = "T", ['ठ'] = "Th", ['ड'] = "D", ['ढ'] = "Dh", ['ण'] = "N",
            ['त'] = "t", ['थ'] = "th", ['द'] = "d", ['ध'] = "dh", ['न'] = "n",
            ['प'] = "p", ['फ'] = "ph", ['ब'] = "b", ['भ'] = "bh", ['म'] = "m",
            ['य'] = "y", ['र'] = "r", ['ल'] = "l", ['ळ'] = "l", ['व'] = "v",
            ['श'] = "sh", ['ष'] = "Sh", ['स'] = "s", ['ह'] = "h",
        };

        private static readonly Dictionary<char, string> NuktaConsonants = new Dictionary<char, string> {
            ['क'] = "k", ['ख'] = "kh", ['ग'] = "g", ['ज'] = "j", ['ड'] = "D", ['ढ'] = "Dh", ['फ'] = "ph",
        };

        private static readonly Dictionary<string, string> HomorganicNasal = new Dictionary<string, string> {
            ["k"] = "ng", ["kh"] = "ng", ["g"] = "ng", ["gh"] = "ng",
            ["ch"] = "ny", ["chh"] = "ny", ["j"] = "ny", ["jh"] = "ny",
            ["T"] = "N", ["Th"] = "N", ["D"] = "N", ["Dh"] = "N",
            ["t"] = "n", ["th"] = "n", ["d"] = "n", ["dh"] = "n",
            ["p"] = "m", ["ph"] = "m", ["b"] = "m", ["bh"] = "m",
        };

        private static readonly Dictionary<string, string> NasalVowelMap = new Dictionary<string, string> {
            ["a"] = "aN", ["aa"] = "aaN", ["i"] = "iN", ["ii"] = "iiN",
            ["u"] = "uN", ["uu"] = "uuN", ["e"] = "eN", ["o"] = "oN",
        };

        private const char Halant = '्';
        private const char Anusvara = 'ं';
        private const char Chandrabindu = 'ँ';
        private const char Visarga = 'ः';
        private const char Nukta = '़';
        private const char OmSign = 'ॐ';

        public bool IsValidSymbol(string symbol) => ValidSet.Contains(symbol);
        public bool IsVowel(string symbol) => VowelSet.Contains(symbol);
        public bool IsGlide(string symbol) => GlideSet.Contains(symbol);

        public string[] UnpackHint(string hint, char separator = ' ') {
            if (string.IsNullOrEmpty(hint)) {
                return new string[0];
            }
            return hint.Split(separator)
                .Where(x => ValidSet.Contains(x))
                .ToArray();
        }

        public string[] Query(string grapheme) {
            if (string.IsNullOrWhiteSpace(grapheme)) {
                return null!;
            }
            string word = kNonDevanagari.Replace(grapheme.Trim(), "");
            if (string.IsNullOrEmpty(word)) {
                return null!;
            }
            var phones = ConvertDevanagari(word);
            return phones.Count == 0 ? null! : phones.ToArray();
        }

        public static List<string> ConvertDevanagari(string word) {
            var phones = new List<string>();
            int i = 0;
            int n = word.Length;

            while (i < n) {
                char ch = word[i];

                if (ch == OmSign) {
                    phones.Add("o");
                    phones.Add("m");
                    i++;
                    continue;
                }

                // Nukta consonant
                if (i + 1 < n && word[i + 1] == Nukta && NuktaConsonants.TryGetValue(ch, out string? nCons)) {
                    i += 2;
                    phones.Add(nCons);
                    if (i < n && word[i] == Halant) {
                        i++;
                    } else if (i < n && Matras.TryGetValue(word[i], out string? nMatra)) {
                        phones.Add(nMatra);
                        i++;
                    } else {
                        phones.Add("a");
                    }
                    continue;
                }

                // Special conjuncts: क्ष (k+Sh), ज्ञ (g+y)
                if (ch == 'क' && i + 2 < n && word[i + 1] == Halant && word[i + 2] == 'ष') {
                    phones.Add("k");
                    phones.Add("Sh");
                    i += 3;
                    if (i < n && word[i] == Halant) {
                        i++;
                    } else if (i < n && Matras.TryGetValue(word[i], out string? m)) {
                        phones.Add(m);
                        i++;
                    } else {
                        phones.Add("a");
                    }
                    continue;
                }

                if (ch == 'ज' && i + 2 < n && word[i + 1] == Halant && word[i + 2] == 'ञ') {
                    phones.Add("g");
                    phones.Add("y");
                    i += 3;
                    if (i < n && word[i] == Halant) {
                        i++;
                    } else if (i < n && Matras.TryGetValue(word[i], out string? m)) {
                        phones.Add(m);
                        i++;
                    } else {
                        phones.Add("a");
                    }
                    continue;
                }

                // Independent vowel
                if (IndepVowels.TryGetValue(ch, out string? v)) {
                    phones.Add(v);
                    i++;
                    continue;
                }

                // Standard consonant
                if (DevConsonants.TryGetValue(ch, out string? cons)) {
                    i++;
                    phones.Add(cons);
                    if (i < n && word[i] == Halant) {
                        i++;
                    } else if (i < n && Matras.TryGetValue(word[i], out string? matra)) {
                        phones.Add(matra);
                        i++;
                    } else {
                        phones.Add("a");
                    }
                    continue;
                }

                // Chandrabindu -> nasalize preceding vowel
                if (ch == Chandrabindu) {
                    if (phones.Count > 0 && NasalVowelMap.TryGetValue(phones[^1], out string? nv)) {
                        phones[^1] = nv;
                    } else {
                        phones.Add("n");
                    }
                    i++;
                    continue;
                }

                // Anusvara -> homorganic nasal before stop, else 'm' at word end or nasal vowel
                if (ch == Anusvara) {
                    string? nextCons = null;
                    if (i + 1 < n && DevConsonants.TryGetValue(word[i + 1], out string? nc)) {
                        nextCons = nc;
                    }
                    if (nextCons != null && HomorganicNasal.TryGetValue(nextCons, out string? hn)) {
                        phones.Add(hn);
                    } else if (i + 1 == n) {
                        phones.Add("m");
                    } else if (phones.Count > 0 && NasalVowelMap.TryGetValue(phones[^1], out string? nv)) {
                        phones[^1] = nv;
                    } else {
                        phones.Add("n");
                    }
                    i++;
                    continue;
                }

                // Visarga
                if (ch == Visarga) {
                    phones.Add("h");
                    i++;
                    continue;
                }

                i++;
            }

            return phones;
        }
    }
}

namespace OpenUtau.Core.DiffSinger {
    [Phonemizer("DiffSinger Sanskrit/Indic Phonemizer", "DIFFS SA", "AudioSphere85", "SA")]
    public class DiffSingerSanskritPhonemizer : DiffSingerG2pPhonemizer {
        protected override string GetDictionaryName() => "dsdict-sa.yaml";
        public override string GetLangCode() => "sa";
        protected override IG2p LoadBaseG2p() => new SanskritG2p();
        protected override string[] GetBaseG2pVowels() => SanskritG2p.Vowels;
        protected override string[] GetBaseG2pConsonants() => SanskritG2p.Consonants;
    }
}
