from modules.captions import create_captions
from modules.dataset import rename_dataset, split_dataset_to_folders
from modules.collector import collect_images_from_folder
from modules.extractor import extract_images_by_numbers, delete_images_by_numbers, restore_by_token
from modules.resizer import resize_images


def main():
    while True:
        print("\n===== LoRA Dataset Generator =====")
        print("1. Create empty caption files")
        print("2. Rename dataset files to sequential order (01, 02, ...)")
        print("3. Split dataset into separate image and caption folders")
        print("4. Collect images from nested folders into a single folder")
        print("5. Select images by number (extract or move to trash)")
        print("6. Resize images to 1024x1024")
        print("7. Exit")
        print("8. Restore an operation by token")
        choice = input("\nSelect an option (1-8): ").strip()

        if choice == "1":
            print("\n--- Creating Caption Files ---")
            input_folder = input("Enter images folder path: ").strip().strip('"')
            output_folder = input("Enter output folder for captions: ").strip().strip('"')
            create_captions(input_folder, output_folder)
        elif choice == "2":
            print("\n--- Renaming Dataset Files ---")
            dataset_folder = input("Enter dataset folder path: ").strip().strip('"')
            rename_dataset(dataset_folder)
        elif choice == "3":
            print("\n--- Splitting Dataset ---")
            dataset_folder = input("Enter dataset folder path: ").strip().strip('"')
            images_folder = input("Enter output folder for images: ").strip().strip('"')
            captions_folder = input("Enter output folder for captions: ").strip().strip('"')
            split_dataset_to_folders(dataset_folder, images_folder, captions_folder)
        elif choice == "4":
            print("\n--- Collecting Images from Nested Folders ---")
            source = input("Enter the source folder path to scan: ").strip().strip('"')
            destination = input("Enter the destination folder path: ").strip().strip('"')
            collect_images_from_folder(source, destination)
        elif choice == "5":
            print("\n--- Select Images by Number ---")
            source = input("Enter the folder with numbered images: ").strip().strip('"')
            numbers = input("Enter image numbers (comma-separated, e.g., 1,5,12): ").strip()
            
            print("\nWhat do you want to do?")
            print("1. Extract images (copy to a folder)")
            print("2. Move images and captions to recoverable trash")
            action = input("Select action (1 or 2): ").strip()
            
            if action == "1":
                output = input("Enter output folder path: ").strip().strip('"')
                extract_images_by_numbers(source, output, numbers)
            elif action == "2":
                captions = input("Caption folder (Enter for workspace settings or beside images): ").strip().strip('"')
                confirm = input(f"Move pairs {numbers} to recoverable trash? (yes/no): ").strip().lower()
                if confirm == "yes":
                    delete_images_by_numbers(source, numbers, caption_folder=captions or None)
                else:
                    print("Move cancelled.")
            else:
                print("Invalid action. Please select 1 or 2.")
        elif choice == "6":
            print("\n--- Resizing Images to 1024x1024 ---")
            source = input("Enter the folder with images to resize: ").strip().strip('"')
            output = input("Enter output folder path: ").strip().strip('"')
            mode = input("Transform (fit, crop, pad, stretch) [fit]: ").strip().lower() or "fit"
            resize_images(source, output, mode=mode)
        elif choice == "8":
            token = input("Restore token: ").strip()
            restore_by_token(token, confirm=lambda: input("Restore these files? (yes/no): ").strip().lower() == "yes")
        elif choice == "7":
            print("Goodbye!")
            break
        else:
            print("Invalid option. Please select 1, 2, 3, 4, 5, 6, 7, or 8.")


if __name__ == "__main__":
    main()
