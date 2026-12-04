from conversation.language import detect_language


assert detect_language("سلام السا، حالت چطوره؟") == "fa"
assert detect_language("Hey ELSA, how are you?") == "en"
assert detect_language("روی Desktop یه فایل به اسم elsa_v27_long_test_filename.txt بساز.") == "fa"
assert detect_language("فایل elsa_v27_long_test_filename.txt رو بنداز تو Trash.") == "fa"
assert detect_language("What is السا?") == "en"
assert detect_language("Deep Learning یعنی چی؟") == "fa"

print("Language detection tests passed ✅")
