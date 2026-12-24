import argparse


def main() -> None:
    parser = argparse.ArgumentParser(description="Echo a prompt in the terminal.")
    parser.add_argument("prompt", help="The prompt to echo.")
    args = parser.parse_args()
    print(args.prompt)


if __name__ == "__main__":
    main()
