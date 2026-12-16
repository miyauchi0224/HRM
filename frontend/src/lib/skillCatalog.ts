/**
 * スキル・資格の入力補完に使う定番一覧。
 * 名前を選ぶと、カテゴリ・発行機関・レベルの候補が自動で入る。
 * （一覧にないものも自由に入力できる）
 */
export interface SkillPreset {
  name: string
  category: 'language' | 'framework' | 'infra' | 'management' | 'lang_spoken' | 'certificate' | 'other'
  organizer?: string
  /** 検索用の読み・別名 */
  keywords?: string
  levels?: string[]
}

const GENERIC_LEVELS = ['初級', '中級', '上級', '実務経験あり']
const KYU = ['1級', '準1級', '2級', '準2級', '3級']

export const SKILL_PRESETS: SkillPreset[] = [
  // 国家資格（IPA）
  { name: 'ITパスポート', category: 'certificate', organizer: 'IPA', keywords: 'iパス あいてぃーぱすぽーと', levels: ['合格'] },
  { name: '情報セキュリティマネジメント', category: 'certificate', organizer: 'IPA', keywords: 'sg せきゅりてぃ', levels: ['合格'] },
  { name: '基本情報技術者', category: 'certificate', organizer: 'IPA', keywords: 'fe きほんじょうほう', levels: ['合格'] },
  { name: '応用情報技術者', category: 'certificate', organizer: 'IPA', keywords: 'ap おうようじょうほう', levels: ['合格'] },
  { name: '情報処理安全確保支援士', category: 'certificate', organizer: 'IPA', keywords: 'sc セキスペ', levels: ['合格', '登録済み'] },
  { name: 'ネットワークスペシャリスト', category: 'certificate', organizer: 'IPA', keywords: 'nw ねすぺ', levels: ['合格'] },
  { name: 'データベーススペシャリスト', category: 'certificate', organizer: 'IPA', keywords: 'db ですぺ', levels: ['合格'] },
  { name: 'プロジェクトマネージャ', category: 'certificate', organizer: 'IPA', keywords: 'pm', levels: ['合格'] },
  { name: 'システムアーキテクト', category: 'certificate', organizer: 'IPA', keywords: 'sa', levels: ['合格'] },
  { name: 'ITストラテジスト', category: 'certificate', organizer: 'IPA', keywords: 'st', levels: ['合格'] },
  // ベンダー資格
  { name: 'AWS Certified Cloud Practitioner', category: 'certificate', organizer: 'AWS', keywords: 'aws クラウドプラクティショナー', levels: ['Foundational'] },
  { name: 'AWS Certified Solutions Architect - Associate', category: 'certificate', organizer: 'AWS', keywords: 'aws saa ソリューションアーキテクト', levels: ['Associate'] },
  { name: 'AWS Certified Solutions Architect - Professional', category: 'certificate', organizer: 'AWS', keywords: 'aws sap ソリューションアーキテクト', levels: ['Professional'] },
  { name: 'AWS Certified Developer - Associate', category: 'certificate', organizer: 'AWS', keywords: 'aws dva デベロッパー', levels: ['Associate'] },
  { name: 'Microsoft Certified: Azure Fundamentals', category: 'certificate', organizer: 'Microsoft', keywords: 'az-900 azure あじゅーる', levels: ['Fundamentals'] },
  { name: 'Microsoft Certified: Azure Administrator Associate', category: 'certificate', organizer: 'Microsoft', keywords: 'az-104 azure', levels: ['Associate'] },
  { name: 'Google Cloud Associate Cloud Engineer', category: 'certificate', organizer: 'Google Cloud', keywords: 'gcp ace', levels: ['Associate'] },
  { name: 'Google Cloud Professional Cloud Architect', category: 'certificate', organizer: 'Google Cloud', keywords: 'gcp pca', levels: ['Professional'] },
  { name: 'CCNA', category: 'certificate', organizer: 'Cisco', keywords: 'しすこ', levels: ['合格'] },
  { name: 'LPIC-1', category: 'certificate', organizer: 'LPI-Japan', keywords: 'linux りなっくす', levels: ['合格'] },
  { name: 'LinuC レベル1', category: 'certificate', organizer: 'LPI-Japan', keywords: 'linux りなっくす', levels: ['合格'] },
  { name: 'Oracle Certified Java Programmer, Silver', category: 'certificate', organizer: 'Oracle', keywords: 'java じゃば ocjp', levels: ['Silver'] },
  { name: 'Oracle Certified Java Programmer, Gold', category: 'certificate', organizer: 'Oracle', keywords: 'java じゃば ocjp', levels: ['Gold'] },
  { name: 'Certified Kubernetes Administrator (CKA)', category: 'certificate', organizer: 'CNCF', keywords: 'k8s くばねてす', levels: ['合格'] },
  { name: 'PMP', category: 'certificate', organizer: 'PMI', keywords: 'ぷろじぇくとまねじめんと', levels: ['合格'] },
  // 一般資格
  { name: '日商簿記検定', category: 'certificate', organizer: '日本商工会議所', keywords: 'ぼき', levels: ['1級', '2級', '3級'] },
  { name: '衛生管理者', category: 'certificate', organizer: '安全衛生技術試験協会', keywords: 'えいせいかんりしゃ', levels: ['第一種', '第二種'] },
  { name: '社会保険労務士', category: 'certificate', organizer: '全国社会保険労務士会連合会', keywords: 'しゃろうし', levels: ['合格', '登録済み'] },
  { name: 'ファイナンシャル・プランニング技能検定', category: 'certificate', organizer: '日本FP協会', keywords: 'fp ふぁいなんしゃる', levels: ['1級', '2級', '3級'] },
  { name: 'メンタルヘルス・マネジメント検定', category: 'certificate', organizer: '大阪商工会議所', keywords: 'めんたるへるす', levels: ['I種', 'II種', 'III種'] },
  { name: '普通自動車第一種運転免許', category: 'certificate', organizer: '公安委員会', keywords: 'うんてんめんきょ 普通免許', levels: ['取得'] },
  // 語学
  { name: 'TOEIC L&R', category: 'lang_spoken', organizer: 'IIBC', keywords: 'とーいっく 英語', levels: ['900点以上', '800点以上', '700点以上', '600点以上'] },
  { name: '英検', category: 'lang_spoken', organizer: '日本英語検定協会', keywords: 'えいけん 英語', levels: KYU },
  { name: 'TOEFL iBT', category: 'lang_spoken', organizer: 'ETS', keywords: 'とーふる 英語', levels: ['100点以上', '80点以上', '60点以上'] },
  { name: '英語（ビジネス会話）', category: 'lang_spoken', keywords: 'えいご english', levels: ['ネイティブ', 'ビジネス', '日常会話'] },
  { name: '中国語（ビジネス会話）', category: 'lang_spoken', keywords: 'ちゅうごくご chinese', levels: ['ネイティブ', 'ビジネス', '日常会話'] },
  { name: 'HSK（中国語検定）', category: 'lang_spoken', organizer: 'HSK日本実施委員会', keywords: 'ちゅうごくご', levels: ['6級', '5級', '4級', '3級'] },
  // プログラミング言語
  ...['Python', 'Java', 'JavaScript', 'TypeScript', 'Go', 'C#', 'C++', 'PHP', 'Ruby', 'Kotlin', 'Swift', 'Rust', 'SQL']
    .map((name): SkillPreset => ({ name, category: 'language', levels: GENERIC_LEVELS })),
  // フレームワーク
  ...['React', 'Next.js', 'Vue.js', 'Angular', 'Django', 'Spring Boot', 'Ruby on Rails', 'Laravel', '.NET', 'Flutter']
    .map((name): SkillPreset => ({ name, category: 'framework', levels: GENERIC_LEVELS })),
  // インフラ
  ...['AWS', 'Azure', 'Google Cloud', 'Docker', 'Kubernetes', 'Terraform', 'Linux', 'ネットワーク設計', 'PostgreSQL', 'Oracle Database']
    .map((name): SkillPreset => ({ name, category: 'infra', levels: GENERIC_LEVELS })),
  // マネジメント
  ...['プロジェクトマネジメント', 'チームリーダー', '要件定義', 'アジャイル / スクラム', '採用面接', '1on1・部下育成']
    .map((name): SkillPreset => ({ name, category: 'management', levels: GENERIC_LEVELS })),
]

export const DEFAULT_SKILL_LEVELS = [...GENERIC_LEVELS, '合格', '取得']

export function findSkillPreset(name: string) {
  return SKILL_PRESETS.find((p) => p.name === name)
}
