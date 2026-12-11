# Trail scoring evaluation (task 1.6)

50 fixed seeds (`pipelines/offline/eval_trails.py`), 7-step trails, before and after the scoring
terms. *Before* is the same build with every scoring weight at 0 (click share only).

| Metric | Before | After |
|---|---|---|
| Steps off topic (similarity to trail < 0.70) | 21.0% | 4.3% |
| Trails with at least one off-topic step | 34 | 12 |
| Steps repeating the previous step's category | 17.0% | 0.3% |
| Trails with a same-category run | 26 | 1 |
| Steps nearly repeating an earlier step (> 0.85) | 9.0% | 6.0% |
| Start-to-end similarity (lower = more surprising) | 0.578 | 0.636 |

Weights (`application.yml`): drift 20 below 0.70 with the seed holding half the centroid,
echo 20 above 0.85, same category 1.5 per step of the run, surprise 2.

## Acceptance: human ratings

**Passed.** Rater 1 marked 49/50 trails coherent (98%), rater 2 43/50 (86%); the bar is 80% each.
Not coherent to at least one rater: Jazz, Hip-hop, Moon and Mitochondria (climb to broad pages
such as Music, Sound, Science), Renaissance (broad eras that backtrack), William Shakespeare
(weak last jump to Charles I) and Taylor Swift (album to song jump). Notes per trail are in the sheet.

Two people mark each trail in `ratings-1.6.csv` `y` (coherent: you can see why each step follows
from the one before, and the trail still feels like one journey) or `n`. Pass: at least 80% `y`
from each rater. Rate the trail, not the topic: a coherent trail about something you find dull is a `y`.

## Trails

| Seed | Before | After |
|---|---|---|
| Silk Road | Silk → Bombyx mori → Morus alba → Morus (plant) → Blackberry → BlackBerry | Parthian Empire → Indo-Parthian kingdom → Kushan Empire → Yuezhi → Bactrian language → Bactria |
| Taylor Swift | Taylor Swift (album) → The Taylor Swift Holiday Collection → Beautiful Eyes → Fearless (Taylor Swift album) → Speak Now → Speak Now (Taylor's Version) | The Life of a Showgirl → Patient Zero (song) → Max Martin → Blinding Lights → After Hours (The Weeknd album) → Save Your Tears |
| Black hole | Supermassive black hole → Sagittarius A* → Messier 87 → Astrophysical jet → Quasar → Active galactic nucleus | Supermassive black hole → Sagittarius A* → Event Horizon Telescope → Messier 87 → Globular cluster → Omega Centauri |
| Byzantine Empire | Justinian I → Justin II → Tiberius II Constantine → Maurice (emperor) → Phocas → Heraclius | Constantine XI Palaiologos → Fall of Constantinople → Ottoman Empire → Osman I → Ertuğrul → Sultanate of Rum |
| Jazz | Music genre → Music → Sound → Phenomenon → Observable → Physics | Music genre → Popular music → Music industry → Singing → Music → Sound |
| Octopus | Senescence → Fecundity → Reproduction → Sexual reproduction → Penis → Human penis | Mollusca → Chambered nautilus → Nautilus → Cephalopod size → Colossal squid → Giant squid |
| Mitochondria | Organelle → Cell (biology) → Life → Matter → Outline of physical science → Natural science | Organelle → Cell (biology) → Life → Matter → Outline of physical science → Natural science |
| Ramen | Narutomaki → Kamaboko → Surimi → Crab stick → Whitefish (fisheries term) → Atlantic cod | Instant noodles → Momofuku Ando → Nissin Foods → Yakisoba → Okonomiyaki → Teppanyaki |
| Riemann hypothesis | Riemann zeta function → Analytic continuation → Analytic function → Power series → Taylor series → Taylor's theorem | Riemann zeta function → Analytic continuation → Analytic function → Holomorphic function → Differentiable function → Smoothness |
| Sourdough | Baker's yeast → Saccharomyces cerevisiae → Escherichia coli → Gram-negative bacteria → Gram-positive bacteria → Gram stain | Baker's yeast → Saccharomyces cerevisiae → Yeast → Hypha → Mycelium → Fungus |
| Ansel Adams | Sierra Club → John Muir → Sierra Nevada → American Cordillera → Aconcagua → Seven Summits | Sierra Club → John Muir → Henry David Thoreau → Walden → Ralph Waldo Emerson → Transcendentalism |
| Bloom filter | Hash table → Hash function → Cryptographic hash function → SHA-1 → SHA-2 → SHA-3 | Data structure → Hash table → Hash function → Cryptographic hash function → Secure Hash Algorithms → SHA-2 |
| Photosynthesis | Plant → Eukaryote → Protist → Kelp → Stramenopile → Brown algae | Plant → Eukaryote → Protist → Kelp → Stramenopile → Brown algae |
| French Revolution | Execution of Louis XVI → Marie Antoinette → Marie Thérèse of France → Louis Antoine, Duke of Angoulême → Henri, Count of Chambord → Louis Philippe I | Execution of Louis XVI → Marie Antoinette → Marie Thérèse of France → Louis Antoine, Duke of Angoulême → Henri, Count of Chambord → Louis Philippe I |
| Chess | Board game → Tabletop game → Game → Sport → Physical activity → Skeletal muscle | History of chess → Chaturanga → Xiangqi → Shogi → Fairy chess piece → Staunton chess set |
| Volcano | Lava → Magma → Igneous rock → Metamorphic rock → Quartzite → Quartz | Lava → Magma → Igneous rock → Metamorphic rock → Quartzite → Quartz |
| Coffee | Coffee bean → Coffea → Coffea arabica → Coffea canephora → Instant coffee → Freeze drying | Coffee bean → Coffea → Coffea canephora → Instant coffee → Nescafé → Nestlé |
| Renaissance | Renaissance humanism → Classical antiquity → Late antiquity → Early Middle Ages → High Middle Ages → Late Middle Ages | Early modern Europe → Industrial Revolution → Second Industrial Revolution → Information Age → Fourth Industrial Revolution → Post–Cold War era |
| Quantum entanglement | Bell's theorem → Einstein–Podolsky–Rosen paradox → Albert Einstein → Hans Albert Einstein → Bernhard Einstein → Einstein family | Wave function collapse → Quantum decoherence → Coherence (physics) → Matter wave → Wave–particle duality → Double-slit experiment |
| William Shakespeare | Anne Hathaway (wife of Shakespeare) → Susanna Hall → Elizabeth Bernard (1608–1670) → Charles I of England → Charles II of England → James II of England | Anne Hathaway (wife of Shakespeare) → Hamnet Shakespeare → Judith Quiney → Susanna Hall → Elizabeth Bernard (1608–1670) → Charles I of England |
| Roman Empire | Roman Republic → Roman Kingdom → Etruscan civilization → Etruscan language → Tyrsenian languages → Paleo-European languages | Byzantine Empire → Constantine XI Palaiologos → Fall of Constantinople → Serbian Despotate → Serbian Empire → Stefan Dušan |
| Dinosaur | Theropoda → Tetanurae → Coelurosauria → Maniraptora → Paraves → Avialae | Bird → Neoaves → Charadriiformes → Auk → Great auk → Penguin |
| Bitcoin | Satoshi Nakamoto → White paper → Philosophy → Ancient Greek → Greek language → Modern Greek | Legality of cryptocurrency by country or territory → Cryptocurrency → Blockchain → Satoshi Nakamoto → Adam Back → Cypherpunk |
| Origami | One thousand origami cranes → Sadako Sasaki → Chazuke → Dashi → Katsuobushi → Skipjack tuna | One thousand origami cranes → Sadako and the Thousand Paper Cranes → Sadako Sasaki → Hibakusha → Kimono → Yukata |
| Antarctica | Antarctic Treaty System → Argentine Antarctica → Tierra del Fuego Province, Argentina → Ushuaia → Southernmost settlements → Puerto Williams | Antarctic Treaty System → Argentine Antarctica → Tierra del Fuego Province, Argentina → Ushuaia → Southernmost settlements → Punta Arenas |
| Ludwig van Beethoven | Bonn → North Rhine-Westphalia → Cologne → Cologne Cathedral → Ulm Minster → Philadelphia City Hall | Wolfgang Amadeus Mozart → Leopold Mozart → Maria Anna Mozart → Mozart family → Karl Thomas Mozart → Franz Xaver Wolfgang Mozart |
| Samurai | Meiji Restoration → Emperor Meiji → Emperor Taishō → Hirohito → Akihito → Naruhito | Tachi → Katana → Japanese sword → Wakizashi → Tantō → Seppuku |
| Tea | Camellia sinensis → Oolong → Gongfu tea → Pu'er tea → Yunnan → Kunming | Camellia sinensis → Black tea → Oolong → Gongfu tea → Pu'er tea → Yunnan |
| Plate tectonics | Divergent boundary → Convergent boundary → Subduction → Lithosphere → Olivine → Peridot | Lithosphere → Earth → Planet → Hydrostatic equilibrium → Fluid mechanics → Physics |
| Vikings | Vinland → Vinland sagas → Erik the Red → Leif Erikson → L'Anse aux Meadows → Newfoundland (island) | Vinland → Vinland sagas → Leif Erikson → Icelandic Commonwealth → Þingvellir → Althing |
| Impressionism | Claude Monet → Rouen Cathedral (Monet series) → Rouen Cathedral → Cologne Cathedral → Ulm Minster → Philadelphia City Hall | Impression, Sunrise → Claude Monet → Rouen Cathedral (Monet series) → Musée d'Orsay → Pierre-Auguste Renoir → Bal du moulin de la Galette |
| Machine learning | Deep learning → Neural network (machine learning) → Convolutional neural network → Transformer (deep learning) → Attention Is All You Need → Ashish Vaswani | Deep learning → Neural network (machine learning) → Convolutional neural network → Transformer (deep learning) → Attention Is All You Need → Attention (machine learning) |
| Ancient Egypt | Prehistoric Egypt → First Dynasty of Egypt → Naqada III → Early Dynastic Period of Egypt → Narmer → Scorpion II | Prehistoric Egypt → First Dynasty of Egypt → Naqada III → Early Dynastic Period of Egypt → Narmer → Scorpion II |
| Western honey bee | Drone (bee) → Queen bee → Africanized bee → Tanganyika Territory → Tanganyika (1961–1964) → Tanzania | Honey bee → Royal jelly → Queen bee → Drone (bee) → Varroa destructor → Colony collapse disorder |
| Moon | Earth → Planet → Hydrostatic equilibrium → Fluid mechanics → Physics → Science | Earth → Planet → Hydrostatic equilibrium → Fluid mechanics → Physics → Science |
| Mount Everest | Edmund Hillary → Tenzing Norgay → Tashi Tenzing → Tenzing Norgay Trainor → Nawang Gombu Sherpa → Nanda Devi | Khumbu Icefall → South Col → Col → Topographic prominence → Aconcagua → Seven Summits |
| Olympic Games | 1896 Summer Olympics → 1900 Summer Olympics → 1904 Summer Olympics → 1908 Summer Olympics → 1912 Summer Olympics → Gustaf V | Olympic sports → Athletics at the Summer Olympics → Athletics at the 2024 Summer Olympics → Athletics at the 2024 Summer Olympics – Men's 100 metres → Noah Lyles → 200 metres |
| Basketball | Team sport → Sport → Physical activity → Skeletal muscle → Vertebrate → Gnathostomata | History of basketball → James Naismith → Rules of basketball → FIBA → FIBA Basketball World Cup → 2027 FIBA Basketball World Cup |
| Chocolate | Human food → Food → Organism → Life → Matter → Outline of physical science | Cocoa bean → Chocolate liquor → Cocoa powder → Hot chocolate → Marshmallow → Gelatin |
| Penicillin | Alexander Fleming → Nobel Prize in Physiology or Medicine → Nobel Prize → Alfred Nobel → Dynamite → Nitroglycerin | Penicillium → Ascomycota → Fungus → Mold → Slime mold → Physarum polycephalum |
| Great Wall of China | New 7 Wonders of the World → Petra → Al-Khazneh → Nabataean Kingdom → Arabia Petraea → Bilad al-Sham | Qin dynasty → Qin Shi Huang → Mausoleum of Qin Shi Huang → Terracotta Army → Emperor of China → Puyi |
| Hip-hop | Music genre → Music → Sound → Phenomenon → Observable → Physics | Popular music → Music industry → Songwriter → Musical composition → Music → Sound |
| Electric vehicle | Electric car → Tesla Model 3 → Tesla Model Y → Tesla, Inc. → Martin Eberhard → Marc Tarpenning | Electric car → Tesla Model 3 → Tesla Model Y → Tesla, Inc. → Martin Eberhard → Marc Tarpenning |
| Coral reef | Coral → Polyp (zoology) → Jellyfish → Box jellyfish → Chironex fleckeri → Irukandji jellyfish | Coral → Polyp (zoology) → Jellyfish → Medusozoa → Cnidaria → Hydrozoa |
| Sushi | Sashimi → Ikizukuri → Kenji Fujimoto → Kim Jong Chul → Kim Jong-nam → Kim Han-sol | Nori → Laverbread → Full breakfast → Black pudding → Blood sausage → Blood as food |
| Cryptography | Theory → Proposition → Meaning (philosophy) → Event (philosophy) → Philosophy → Ancient Greek | RSA cryptosystem → RSA problem → RSA Factoring Challenge → RSA numbers → General number field sieve → Integer factorization |
| Leonardo da Vinci | Vitruvian Man → Vitruvius → Ballista → Onager (weapon) → Mangonel → Trebuchet | Virgin of the Rocks → Sfumato → Chiaroscuro → Tenebrism → Caravaggio → The Calling of Saint Matthew |
| Ottoman Empire | Osman I → Orhan → Murad I → Bayezid I → Mehmed I → Murad II | Osman I → Ertuğrul → Sultanate of Rum → Ilkhanate → Timurid Empire → Timur |
| Tardigrade | Panarthropoda → Arthropod → Chelicerata → Sea spider → Xiphosura → Horseshoe crab | Panarthropoda → Arthropod → Chelicerata → Sea spider → Xiphosura → Atlantic horseshoe crab |
| Jupiter | Great Red Spot → Great Dark Spot → Neptune → Uranus → Uranus (mythology) → Gaia | Jupiter (god) → Saturn (mythology) → Cronus → Uranus (mythology) → Caelus → Aether (mythology) |
